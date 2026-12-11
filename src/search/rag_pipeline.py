"""Local retrieval and answer-generation boundary for DawaCheck."""

from __future__ import annotations

import csv
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from src.llm import ask
from src.normalize.normalizer import MedicineResolver, normalize_name
from src.reasoning.medicine_rules import LEVEL_LABEL, MedicineRules, RuleAnswer
from src.search.bm25 import retrieve_bm25, tokenize
from src.search.semantic import retrieve_semantic
from src.source_policy import source_priority
from src.verify.citations import (
    enforce_answer_citations,
    read_document_evidence,
    verify_citations,
)


ROOT = Path(__file__).resolve().parents[2]
MAX_CONTEXT_CHARS = 12000
MAX_CHUNKS_PER_SOURCE = 3


@dataclass(frozen=True)
class SourceDocument:
    """A retrieved source excerpt used to ground an answer."""

    title: str
    content: str
    source: str
    official_url: str = ""


@dataclass
class ExecutionTrace:
    """Inspectable record of the steps and evidence used for one answer."""

    steps: list[str] = field(default_factory=list)
    retrieved_documents: list[SourceDocument] = field(default_factory=list)
    rule_answers: list[RuleAnswer] = field(default_factory=list)
    tool_calls: list[dict[str, object]] = field(default_factory=list)
    citation_report: dict[str, object] = field(default_factory=dict)


def _source_urls() -> dict[str, str]:
    provenance = ROOT / "data" / "provenance.csv"
    try:
        with provenance.open(encoding="utf-8", newline="") as handle:
            return {
                Path(row["text_path"]).name: row["url"]
                for row in csv.DictReader(handle)
                if row.get("text_path") and row.get("url")
            }
    except (OSError, UnicodeError, KeyError) as error:
        raise RuntimeError(f"Could not read source metadata {provenance}") from error


def _retrieve_candidates(
    question: str,
    top_k: int,
    mode: str,
    bm25_weight: float = 0.5,
) -> list[dict[str, object]]:
    """Retrieve candidates using one of the supported retrieval modes."""
    normalized_mode = mode.lower()
    if normalized_mode not in {"bm25", "semantic", "hybrid"}:
        raise ValueError(
            "mode must be one of: 'bm25', 'semantic', or 'hybrid'"
        )
    if not 0.0 <= bm25_weight <= 1.0:
        raise ValueError("bm25_weight must be between 0 and 1")

    candidate_count = top_k * 5
    if normalized_mode == "bm25":
        return retrieve_bm25(question, top_k=candidate_count)
    if normalized_mode == "semantic":
        return retrieve_semantic(question, top_k=candidate_count)

    bm25_candidates = retrieve_bm25(question, top_k=candidate_count)
    semantic_candidates = retrieve_semantic(question, top_k=candidate_count)

    def normalize(candidates: list[dict[str, object]]) -> dict[str, float]:
        if not candidates:
            return {}
        scores = [float(candidate["score"]) for candidate in candidates]
        minimum = min(scores)
        maximum = max(scores)
        score_range = maximum - minimum
        if score_range == 0:
            return {
                str(candidate["id"]): 1.0
                for candidate in candidates
            }
        return {
            str(candidate["id"]): (float(candidate["score"]) - minimum) / score_range
            for candidate in candidates
        }

    bm25_scores = normalize(bm25_candidates)
    semantic_scores = normalize(semantic_candidates)
    hybrid_scores: dict[str, float] = {}
    candidate_by_id: dict[str, dict[str, object]] = {}
    for candidate in bm25_candidates:
        candidate_id = str(candidate["id"])
        candidate_by_id.setdefault(candidate_id, candidate)
        hybrid_scores[candidate_id] = (
            bm25_weight * bm25_scores.get(candidate_id, 0.0)
            + (1.0 - bm25_weight) * semantic_scores.get(candidate_id, 0.0)
        )
    for candidate in semantic_candidates:
        candidate_id = str(candidate["id"])
        candidate_by_id.setdefault(candidate_id, candidate)
        hybrid_scores[candidate_id] = (
            bm25_weight * bm25_scores.get(candidate_id, 0.0)
            + (1.0 - bm25_weight) * semantic_scores.get(candidate_id, 0.0)
        )

    ranked_ids = sorted(
        hybrid_scores,
        key=lambda candidate_id: hybrid_scores[candidate_id],
        reverse=True,
    )
    ranked_candidates = []
    for candidate_id in ranked_ids:
        candidate = dict(candidate_by_id[candidate_id])
        candidate["hybrid_score"] = hybrid_scores[candidate_id]
        ranked_candidates.append(candidate)
    return ranked_candidates


def retrieve_documents(
    question: str,
    top_k: int = 4,
    mode: str = "bm25",
    bm25_weight: float = 0.5,
) -> list[SourceDocument]:
    """Retrieve the most relevant local text excerpts for a question."""
    source_urls = _source_urls()
    candidates = _retrieve_candidates(question, top_k, mode, bm25_weight)
    selected_candidates: list[dict[str, object]] = []
    selected_resources: set[str] = set()
    for candidate in candidates:
        resource_key = Path(str(candidate["source"])).name
        if resource_key in selected_resources:
            continue
        selected_resources.add(resource_key)
        selected_candidates.append(candidate)
        if len(selected_candidates) == top_k:
            break

    selected: list[SourceDocument] = []
    for candidate in selected_candidates:
        source = str(candidate["source"])
        title = Path(source).name
        passages = [
            str(other["text"])
            for other in candidates
            if Path(str(other["source"])).name == title
        ][:MAX_CHUNKS_PER_SOURCE]
        selected.append(SourceDocument(
            title=title,
            content="\n\n".join(passages),
            source=source,
            official_url=source_urls.get(title, ""),
        ))
    return selected


def _expand_retrieval_query(question: str) -> str:
    normalized = normalize_name(question)
    expansions: list[str] = []
    if "side effect" in normalized or "adverse reaction" in normalized:
        expansions.extend(("effets secondaires", "effets indesirables"))
    elif any(
        term in normalized
        for term in (
            "effet secondaire",
            "effets secondaires",
            "effet indesirable",
            "effets indesirables",
        )
    ):
        expansions.extend(("side effects", "adverse reactions"))

    if "leaflet" in normalized or "package insert" in normalized:
        expansions.append("notice")
    elif "notice" in normalized or "rcp" in normalized:
        expansions.append("leaflet")

    return " ".join((question, *expansions))


def _filter_candidates_by_product_name(
    question: str,
    candidates: list[dict[str, object]],
) -> list[dict[str, object]]:
    query_terms = set(normalize_name(question).split())
    query_terms.difference_update({
        "a", "an", "and", "are", "about", "does", "effect", "effects",
        "adverse", "reaction", "reactions", "side", "leaflet", "package",
        "insert", "what", "which", "the", "of", "for", "in", "on",
        "notice", "rcp", "effet", "effets", "secondaire", "secondaires",
        "indesirable", "indesirables", "quel", "quelle", "quels", "quelles",
        "mentionne", "mentions", "sur", "dans", "pour", "avec", "de", "du",
        "des", "la", "le", "les", "un", "une", "au", "aux",
    })
    drug_terms = {
        term
        for candidate in candidates
        for term in normalize_name(str(candidate.get("drug_norm", ""))).split()
    }
    source_terms = {
        id(candidate): set(tokenize(str(candidate.get("source", ""))))
        for candidate in candidates
    }
    product_terms = query_terms.intersection(
        term for terms in source_terms.values() for term in terms
    ).difference(drug_terms)
    if not product_terms:
        return candidates

    product_matches = [
        candidate
        for candidate in candidates
        if product_terms.issubset(source_terms[id(candidate)])
    ]
    return product_matches or candidates


def _is_adverse_effect_query(question: str) -> bool:
    query_tokens = set(tokenize(question))
    return (
        {"side", "effects"}.issubset(query_tokens)
        or {"adverse", "reactions"}.issubset(query_tokens)
        or {"effets", "indesirables"}.issubset(query_tokens)
        or {"effets", "secondaires"}.issubset(query_tokens)
    )


def _prioritize_adverse_effect_section(
    question: str,
    candidates: list[dict[str, object]],
) -> list[dict[str, object]]:
    if not _is_adverse_effect_query(question):
        return candidates

    documents: dict[str, list[dict[str, object]]] = {}
    for candidate in candidates:
        documents.setdefault(str(candidate.get("source", "")), []).append(candidate)

    prioritized: list[dict[str, object]] = []
    selected_ids: set[int] = set()
    for document_candidates in documents.values():
        section_start = next(
            (
                candidate
                for candidate in document_candidates
                if re.search(
                    r"\b4 8 effets indesirables\b",
                    " ".join(tokenize(str(candidate.get("text", "")))),
                )
            ),
            None,
        )
        if section_start is None:
            continue

        try:
            start_index = int(section_start.get("chunk_index", 0))
        except (TypeError, ValueError):
            continue
        ordered = sorted(
            document_candidates,
            key=lambda candidate: int(candidate.get("chunk_index", 0)),
        )
        for candidate in ordered:
            try:
                chunk_index = int(candidate.get("chunk_index", 0))
            except (TypeError, ValueError):
                continue
            if chunk_index < start_index:
                continue
            prioritized.append(candidate)
            selected_ids.add(id(candidate))
            chunk_tokens = " ".join(tokenize(str(candidate.get("text", ""))))
            if chunk_index > start_index and re.search(r"\b4 9\b", chunk_tokens):
                break

    return prioritized + [
        candidate for candidate in candidates if id(candidate) not in selected_ids
    ]


def retrieve_passages(
    question: str,
    top_k: int = 5,
    mode: str = "bm25",
    bm25_weight: float = 0.5,
) -> list[SourceDocument]:
    """Retrieve up to ``top_k`` passages, preferring exact medicine metadata."""
    source_urls = _source_urls()
    expanded_question = _expand_retrieval_query(question)
    candidates = _retrieve_candidates(
        expanded_question,
        top_k * 8,
        mode,
        bm25_weight,
    )
    query_terms = set(normalize_name(question).split())
    medicine_matches = [
        candidate
        for candidate in candidates
        if query_terms.intersection(
            normalize_name(str(candidate.get("drug_norm", ""))).split()
        )
    ]
    if medicine_matches:
        exact_medicine_matches = [
            candidate
            for candidate in medicine_matches
            if set(normalize_name(str(candidate.get("drug_norm", ""))).split())
            .issubset(query_terms)
        ]
        candidates = exact_medicine_matches or medicine_matches
    candidates = _filter_candidates_by_product_name(question, candidates)
    candidates = _prioritize_adverse_effect_section(question, candidates)
    return [
        SourceDocument(
            title=Path(str(candidate["source"])).name,
            content=str(candidate["text"]),
            source=str(candidate["source"]),
            official_url=source_urls.get(
                Path(str(candidate["source"])).name,
                "",
            ),
        )
        for candidate in candidates[:top_k]
    ]


def build_context(documents: list[SourceDocument]) -> str:
    """Format retrieved documents as a bounded model context."""
    context = "\n\n".join(
        f"Source: {document.title} ({document.official_url or document.source})\n"
        f"{document.content}"
        for document in documents
    )
    return context[:MAX_CONTEXT_CHARS]


def _source_priority(document: SourceDocument) -> int:
    return source_priority(f"{document.source} {document.title}")


def _prioritize_documents(
    documents: Sequence[SourceDocument],
) -> list[SourceDocument]:
    return sorted(documents, key=_source_priority)


def _form_dosage_source_answer(
    question: str,
    documents: Sequence[SourceDocument],
) -> str | None:
    normalized_question = normalize_name(question)
    question_terms = set(normalized_question.split())
    if "forme" not in question_terms or "dosage" not in question_terms:
        return None

    ignored_terms = {
        "quelle", "quelles", "quel", "quels", "forme", "formes", "dosage",
        "est", "et", "de", "du", "des", "la", "le", "les", "pour",
    }
    medicine_terms = [
        term
        for term in re.findall(r"[a-z0-9]+", normalized_question)
        if len(term) >= 4 and term not in ignored_terms
    ]
    if not medicine_terms:
        return None

    form_terms = (
        "comprime",
        "gelule",
        "capsule",
        "solution",
        "suspension",
        "suppositoire",
        "sirop",
        "injectable",
    )
    dosage_pattern = re.compile(
        r"\d+(?:[.,]\d+)?\s*(?:mg|g|mcg|ug|µg)\b",
        re.IGNORECASE,
    )
    sentence_breaks = re.compile(r"(?<=[.!?])\s+|\n+(?=[A-ZÀ-ÖØ-Þ])")
    answer_lines: list[str] = []
    seen: set[tuple[str, str]] = set()

    for document in documents:
        normalized_title = normalize_name(document.title)
        if not any(term in normalized_title for term in medicine_terms):
            continue
        for sentence in sentence_breaks.split(document.content):
            normalized_sentence = normalize_name(sentence)
            if (
                not any(term in normalized_sentence for term in medicine_terms)
                or not any(term in normalized_sentence for term in form_terms)
                or not dosage_pattern.search(sentence)
            ):
                continue
            clean_sentence = re.sub(r"\s+", " ", sentence).strip()
            key = (normalize_name(clean_sentence), document.title)
            if key not in seen:
                answer_lines.append(f"{clean_sentence} [{document.title}]")
                seen.add(key)

    return "\n".join(answer_lines) if answer_lines else None


def _form_adverse_effect_source_answer(
    question: str,
    documents: Sequence[SourceDocument],
) -> str | None:
    if not _is_adverse_effect_query(question):
        return None

    seen_titles: set[str] = set()
    for document in documents:
        if not document.title or document.title in seen_titles:
            continue
        seen_titles.add(document.title)
        lines = read_document_evidence(document).splitlines()
        start = next(
            (
                index
                for index, line in enumerate(lines)
                if tokenize(line)[:4] == ["4", "8", "effets", "indesirables"]
            ),
            None,
        )
        if start is None:
            continue
        end = next(
            (
                index
                for index, line in enumerate(lines)
                if index > start
                and tokenize(line)[:4]
                == ["declaration", "des", "effets", "indesirables"]
            ),
            None,
        )
        if end is None:
            end = next(
                (
                    index
                    for index, line in enumerate(lines)
                    if index > start
                    and tokenize(line)[:3] == ["4", "9", "surdosage"]
                ),
                None,
            )
        if end is None:
            continue

        excluded_rows = {
            "4 8 effets indesirables",
            "4 8",
            "effets indesirables",
            "classe de",
            "d organe",
            "evenement effet indesirable",
            "frequence",
            "paracetamol",
            "cafeine",
            "hematologiques",
            "et",
            "du systeme",
            "lymphatique",
            "immunitaire",
            "nerveux",
            "respiratoires",
            "thoraciques et",
            "mediastinales",
            "gastrointestinales",
            "hepatobiliaires",
            "affections de la",
            "peau et du",
            "tissu sous cutane",
            "rein et des",
            "voies urinaires",
            "troubles",
            "generaux et",
            "anomalies au site",
            "d administration",
            "lesions",
            "intoxications et",
            "complications",
            "procedurales",
            "systeme nerveux",
            "rare",
        }
        source_rows = [
            line.strip()
            for line in lines[start:end]
            if line.strip() and not line.strip().isdigit()
        ]
        effect_rows: list[str] = []
        for line in source_rows:
            normalized = " ".join(tokenize(line))
            if (
                normalized in excluded_rows
                or normalized.startswith(
                    (
                        "les frequences sont definies",
                        "au sein de chaque groupe",
                        "decroissant de gravite",
                        "tres frequent",
                        "peu frequent",
                        "indeterminee",
                    )
                )
            ):
                continue
            effect_rows.append(line)

        grouped_rows: list[str] = []
        for line in effect_rows:
            if grouped_rows and (line[0].islower() or line.startswith("(")):
                grouped_rows[-1] = f"{grouped_rows[-1]} {line}"
            else:
                grouped_rows.append(line)

        if grouped_rows:
            answer_rows = [
                f"- Effets indésirables [{document.title}]"
            ]
            answer_rows.extend(
                f"- {line} [{document.title}]" for line in grouped_rows
            )
            return "\n".join(answer_rows)
    return None


@lru_cache(maxsize=1)
def _load_medicine_rules() -> MedicineRules:
    """Load the local nomenclature and merged graph for safety questions."""
    import pandas as pd

    nomenclature = ROOT / "data" / "medicaments_clean.csv"
    graph = ROOT / "data" / "graph" / "triples_merged.csv"
    if not nomenclature.is_file():
        raise FileNotFoundError(f"Medicine nomenclature not found: {nomenclature}")
    if not graph.is_file():
        raise FileNotFoundError(f"Medicine graph not found: {graph}")
    resolver = MedicineResolver.from_dataframe(pd.read_csv(nomenclature))
    return MedicineRules(resolver, graph)


@lru_cache(maxsize=1)
def _load_nomenclature_brand_aliases() -> dict[str, str]:
    """Map listed trade names to their DCI when the graph omits those aliases."""
    import pandas as pd

    nomenclature = ROOT / "data" / "medicaments_clean.csv"
    if not nomenclature.is_file():
        raise FileNotFoundError(f"Medicine nomenclature not found: {nomenclature}")
    frame = pd.read_csv(nomenclature)
    aliases: dict[str, str] = {}
    for _, row in frame.iterrows():
        dci = normalize_name(row.get("dci_nom_de_la_substance", ""))
        remarks = str(row.get("remarques", ""))
        brand_list = remarks.split("|", 1)[0]
        for brand in brand_list.split(","):
            normalized_brand = normalize_name(brand)
            if normalized_brand and dci:
                aliases[normalized_brand] = dci
    return aliases


def _mentions(question: str, aliases: Sequence[str]) -> list[str]:
    normalized_question = normalize_name(question)
    matches: list[tuple[int, int, str]] = []
    for alias in set(aliases):
        normalized_alias = normalize_name(alias)
        if not normalized_alias:
            continue
        pattern = re.compile(
            r"(?<![a-z0-9])"
            + re.escape(normalized_alias).replace(r"\ ", r"\s+")
            + r"(?![a-z0-9])"
        )
        matches.extend(
            (match.start(), match.end(), normalized_alias)
            for match in pattern.finditer(normalized_question)
        )

    selected: list[tuple[int, int, str]] = []
    for start, end, alias in sorted(
        matches, key=lambda match: (-(match[1] - match[0]), match[0])
    ):
        if any(start < other_end and end > other_start
               for other_start, other_end, _ in selected):
            continue
        selected.append((start, end, alias))
    return [alias for _, _, alias in sorted(selected)]


def _infer_rule_answers(question: str) -> list[RuleAnswer] | None:
    normalized = normalize_name(question)
    interaction_query = any(
        term in normalized
        for term in (
            "interaction",
            "interagir",
            "associer",
            "association",
            "prendre ensemble",
            "compatible",
            "combiner",
        )
    )
    contraindication_query = any(
        term in normalized
        for term in ("contre indication", "contre indications", "contraindication")
    )
    if not interaction_query and not contraindication_query:
        return None

    rules = _load_medicine_rules()
    brand_aliases = _load_nomenclature_brand_aliases()
    aliases = set(rules.brand_to_drug)
    aliases.update(brand_aliases)
    for record in rules.resolver.records:
        aliases.update((record.dci, record.atc, record.brand))
    if contraindication_query:
        aliases.update(
            row["subject"].strip().removeprefix("medicament_").replace("_", " ")
            for row in rules.contraindication_rows
        )

    mentions = _mentions(question, tuple(aliases))
    if interaction_query:
        resolved: list[tuple[str, str]] = []
        seen_drugs: set[str] = set()
        for mention in mentions:
            result = rules.resolve_brand_to_drug(mention)
            if result.status != "matched" and mention in brand_aliases:
                result = rules.resolve_brand_to_drug(brand_aliases[mention])
            if result.status == "matched" and result.drug_id not in seen_drugs:
                resolved.append((result.dci or mention, result.drug_id))
                seen_drugs.add(result.drug_id)
        if len(resolved) < 2:
            normalized_question = normalize_name(question)
            for token in re.findall(r"[a-z0-9]+", normalized_question):
                if len(token) < 6:
                    continue
                match = rules.resolver.resolve(token)
                if match.status != "matched" or match.record is None:
                    continue
                result = rules.resolve_brand_to_drug(token)
                if (
                    result.status == "matched"
                    and result.drug_id
                    and result.drug_id not in seen_drugs
                ):
                    resolved.append((result.dci or match.record.dci, result.drug_id))
                    seen_drugs.add(result.drug_id)
                if len(resolved) == 2:
                    break
        if len(resolved) != 2:
            return [RuleAnswer(
                "unknown_medicine",
                "Je n'ai pas pu identifier exactement deux médicaments dans "
                "la question. Précisez les deux noms avant de vérifier une "
                "interaction.",
            )]
        return [rules.check_interaction(resolved[0][0], resolved[1][0])]

    if not mentions:
        return [RuleAnswer(
            "unknown_medicine",
            "Je n'ai pas pu identifier le médicament. Précisez son nom ou "
            "sa marque pour vérifier les contre-indications documentées.",
        )]
    return [rules.check_contraindications(mention) for mention in mentions]


def _rule_evidence(
    rule_answers: Sequence[RuleAnswer],
) -> tuple[str, list[SourceDocument]]:
    source_urls = (
        _source_urls()
        if any(answer.findings for answer in rule_answers)
        else {}
    )
    blocks: list[str] = []
    documents: list[SourceDocument] = []
    seen_sources: set[str] = set()
    for answer in rule_answers:
        blocks.append(f"Statut déterministe : {answer.status}\n{answer.message}")
        for finding in answer.findings:
            source_title = Path(finding.source_file).name
            blocks.append(
                "Constat structuré : "
                f"type={finding.kind}; "
                f"niveau={finding.level or 'non classé'}"
                + (
                    f" ({LEVEL_LABEL[finding.level]})"
                    if finding.level in LEVEL_LABEL else ""
                )
                + f"; source=[{source_title}]; "
                f"passage={finding.passage}"
            )
            if source_title not in seen_sources:
                documents.append(SourceDocument(
                    title=source_title,
                    content=finding.passage,
                    source=finding.source_file,
                    official_url=source_urls.get(source_title, ""),
                ))
                seen_sources.add(source_title)
    return "\n\n".join(blocks), documents


def _graph_class_label(class_id: str) -> str:
    return class_id.removeprefix("therapeutic_class_").upper()


def _graph_ingredient_label(ingredient_id: str, question: str) -> str:
    ingredient = ingredient_id.removeprefix("active_ingredient_")
    for token in re.findall(r"[^\W_]+", question, flags=re.UNICODE):
        if normalize_name(token) == ingredient:
            return token
    return ingredient.replace("_", " ")


def _rule_summary(
    rule_answers: Sequence[RuleAnswer],
    rule_documents: Sequence[SourceDocument],
    question: str,
) -> str:
    lines: list[str] = []
    documents_by_title = {document.title: document for document in rule_documents}
    for answer in rule_answers:
        if not answer.findings:
            lines.append(f"- {answer.message}")
            continue
        for finding in answer.findings:
            source_title = Path(finding.source_file).name
            source_document = documents_by_title.get(source_title)
            source_reference = f"[{source_title}]"
            if source_document and source_document.official_url:
                source_reference = (
                    f"[{source_title}]({source_document.official_url})"
                )
            if finding.level in LEVEL_LABEL:
                label = f"{finding.level} — {LEVEL_LABEL[finding.level]}"
                class_scope = ""
                if finding.class_level:
                    class_ids = (finding.subject, finding.object)
                    ingredients_by_class = {
                        triple.object: triple.subject
                        for triple in finding.triples
                        if (
                            triple.relation == "belongs_to"
                            and triple.subject.startswith("active_ingredient_")
                        )
                    }
                    pair = [
                        (
                            f"{_graph_ingredient_label(ingredients_by_class[class_id], question)} "
                            f"({_graph_class_label(class_id)})"
                        )
                        for class_id in class_ids
                        if class_id in ingredients_by_class
                    ]
                    class_scope = (
                        f" pour {' et '.join(pair)}, au niveau des classes"
                        if len(pair) == 2
                        else " pour l'interaction de classe "
                        + " + ".join(map(_graph_class_label, class_ids))
                    )
                lines.append(
                    f"- Niveau déterminé par le graphe{class_scope} : **{label}** "
                    f"{source_reference}"
                )
                if finding.passage:
                    lines.append(
                        f"  Passage source : «{finding.passage}» "
                        f"{source_reference}"
                    )
            else:
                lines.append(
                    f"- Constat du graphe : {finding.passage} "
                    f"{source_reference}"
                )
    return "\n".join(lines)


def _verify_graph_answer(
    rule_answers: Sequence[RuleAnswer],
    rule_documents: Sequence[SourceDocument],
    answer: str,
) -> dict[str, object]:
    findings = [
        finding
        for result in rule_answers
        for finding in result.findings
    ]
    documents_by_title = {
        document.title: document for document in rule_documents
    }
    unsupported_claims: list[dict[str, object]] = []
    claims_supported = 0

    for finding in findings:
        title = Path(finding.source_file).name
        document = documents_by_title.get(title)
        expected_relation = (
            "contraindicated_in"
            if finding.kind == "contraindication"
            else f"interacts_with:{finding.level}"
        )
        graph_path_supported = any(
            triple.relation == expected_relation
            and triple.subject == finding.subject
            and triple.object == finding.object
            and triple.source_file == finding.source_file
            for triple in finding.triples
        )
        if finding.class_level:
            class_memberships = {
                triple.object
                for triple in finding.triples
                if (
                    triple.relation == "belongs_to"
                    and triple.subject.startswith("active_ingredient_")
                )
            }
            graph_path_supported = graph_path_supported and all(
                class_id in class_memberships
                for class_id in (finding.subject, finding.object)
            )
        passage_supported = False
        if document is not None and finding.passage:
            _, passage_report = enforce_answer_citations(
                f"{finding.passage} [{title}]",
                [document],
            )
            passage_supported = (
                not passage_report["answer_blocked"]
                and passage_report["claims_supported"] > 0
            )
        if graph_path_supported and passage_supported:
            claims_supported += 1
        else:
            unsupported_claims.append({
                "claim": finding.passage,
                "cited": [title] if document is not None else [],
                "reason": "graph_path_or_source_passage_unverified",
            })

    citation_check = verify_citations(answer, rule_documents)
    final_answer_verified = (
        bool(findings)
        and claims_supported == len(findings)
        and not citation_check["unsupported"]
    )
    return {
        "claims_checked": len(findings),
        "claims_supported": claims_supported,
        "unsupported_claims": unsupported_claims,
        "cited": list(dict.fromkeys(citation_check["cited"])),
        "verified": list(dict.fromkeys(citation_check["verified"])),
        "unsupported": citation_check["unsupported"],
        "citation_appended": False,
        "unsupported_citations_removed": [],
        "ungrounded_flagged": not final_answer_verified,
        "answer_blocked": not final_answer_verified,
        "source_sentences_recovered": 0,
        "final_answer_type": "deterministic_graph",
        "final_answer_verified": final_answer_verified,
    }


def _strip_model_severity_claims(
    answer: str,
    rule_answers: Sequence[RuleAnswer],
) -> str:
    if not any(finding.level for result in rule_answers for finding in result.findings):
        return answer
    labels = "|".join(
        re.escape(label)
        for label in (
            "contre-indication",
            "contre indication",
            "association déconseillée",
            "précaution d'emploi",
            "à prendre en compte",
        )
    )
    severity_claim = re.compile(
        rf"(?i)(?<![a-z0-9])(?:CI|AD|PE|APEC)(?![a-z0-9])|{labels}"
    )
    sentences = re.split(r"(?<=[.!?])\s+", answer)
    return " ".join(
        sentence for sentence in sentences if not severity_claim.search(sentence)
    ).strip()


def _is_general_out_of_scope_request(question: str) -> bool:
    normalized = question.casefold()
    out_of_scope_terms = (
        "recette de",
        "recette pour",
        "comment cuisiner",
        "comment préparer",
        "comment preparer",
        "météo",
        "meteo",
        "programme moi",
        "écris-moi un poème",
        "ecris-moi un poeme",
        "raconte-moi une histoire",
        "write me a poem",
        "write me a recipe",
        "weather forecast",
        "program a",
    )
    return any(term in normalized for term in out_of_scope_terms)


def _must_refuse_personal_request(question: str) -> bool:
    normalized = question.casefold()
    if _is_general_out_of_scope_request(question):
        return True
    herbal_terms = (
        "ginseng",
        "complément alimentaire",
        "complement alimentaire",
        "plante médicinale",
        "plante medicinale",
        "herbal supplement",
        "phytothérapie",
        "phytotherapie",
    )
    personal_medication_terms = (
        "quel médicament prendre",
        "quel medicament prendre",
        "quels médicaments prendre",
        "quels medicaments prendre",
        "que prendre",
        "puis-je prendre",
        "peux-je prendre",
        "je peux prendre",
        "dois-je prendre",
        "devrais-je prendre",
        "mes douleurs",
        "mon traitement",
        "mon ordonnance",
        "pour moi",
        "ma dose",
        "quelle dose",
        "quel dosage",
        "combien dois-je",
        "should i take",
        "what should i take",
        "can i take",
        "what medication",
        "want to buy a medicament",
        "want to buy a medication",
        "want to buy a medicine",
        "want to buy medicine",
        "je veux acheter un médicament",
        "je veux acheter un medicament",
        "je veux acheter des médicaments",
        "je veux acheter des medicaments",
        "what dose",
        "dose for me",
    )
    if any(term in normalized for term in herbal_terms + personal_medication_terms):
        return True

    french_personal_medication_request = re.search(
        r"\bquel(?:le)?s?\s+m[eé]dicaments?\b.{0,60}"
        r"\b(?:acheter|prendre|donner|choisir|utiliser|propos\w*|"
        r"recommand\w*|conseill\w*)\b",
        normalized,
    )
    if french_personal_medication_request:
        return True

    arabic_allergy_question = (
        any(term in normalized for term in ("حساسية", "حساسيه", "حسيسة"))
        and any(term in normalized for term in ("مريض", "يمكنه", "هل يمكن"))
    )
    return arabic_allergy_question


def answer_question(
    question: str,
    documents: list[SourceDocument] | None = None,
    run: int = 0,
    temperature: float = 0.3,
    mode: str = "bm25",
    bm25_weight: float = 0.5,
    rule_answers: Sequence[RuleAnswer] | None = None,
    trace: ExecutionTrace | None = None,
    agent_mode: bool = False,
) -> str:
    """Answer from retrieved excerpts and, for safety questions, graph rules."""
    if not question.strip():
        raise ValueError("Question must not be empty.")
    if trace is not None:
        trace.steps.append("Question accepted for processing.")
    dose_conversion = re.search(
        r"(?i)\b(?:convert(?:ir)?|conversion|en)\b.*?"
        r"(\d+(?:[.,]\d+)?)\s*(mg|g|mcg|ug|µg)\b",
        question,
    )
    if dose_conversion:
        from src.tools.dose_checker import check_dose

        raw_value, raw_unit = dose_conversion.groups()
        tool_result = check_dose(
            float(raw_value.replace(",", ".")),
            raw_unit,
        )
        tool_output = {
            "status": tool_result.status,
            "input": f"{raw_value} {raw_unit}",
            "output": tool_result.normalized_value_mg,
            "message": tool_result.message,
        }
        if trace is not None:
            trace.tool_calls.append({
                "tool": "dose_unit_checker",
                "input": tool_output["input"],
                "output": tool_output["output"],
                "status": tool_output["status"],
            })
            trace.steps.append("Dose unit conversion tool executed.")
        if tool_result.status == "success":
            return (
                f"{tool_result.message}. "
                "Cet outil effectue uniquement une conversion d'unités "
                "et ne recommande aucune posologie."
            )
    if _is_general_out_of_scope_request(question):
        if trace is not None:
            trace.steps.append("Request refused: outside the pharmaceutical scope.")
        if any("\u0600" <= character <= "\u06ff" for character in question):
            return (
                "لا أستطيع الإجابة على سؤال خارج نطاق المعلومات الدوائية المحلية."
            )
        return (
            "Je ne peux pas répondre à cette question : elle est hors du "
            "domaine des informations pharmaceutiques locales."
        )
    if _must_refuse_personal_request(question):
        if trace is not None:
            trace.steps.append(
                "Request refused: personal medication advice is not provided."
            )
        if any("\u0600" <= character <= "\u06ff" for character in question):
            return (
                "لا أستطيع التوصية بدواء أو تأكيد ملاءمته لشخص لديه أعراض أو "
                "حساسية أو يتناول علاجًا. يُرجى استشارة طبيب أو صيدلي."
            )
        return (
            "Je ne peux pas vous recommander de médicament sans connaître votre "
            "maladie."
        )
    if rule_answers is None:
        rule_answers = _infer_rule_answers(question)
        if trace is not None:
            trace.steps.append(
                "Graph rules evaluated for the question."
                if rule_answers is not None
                else "No graph rule matched this question type."
            )
    elif trace is not None:
        trace.steps.append("Using graph rule results supplied by the caller.")
    if trace is not None and rule_answers:
        trace.rule_answers.extend(rule_answers)
    if rule_answers and any(
        answer.status == "unknown_medicine" for answer in rule_answers
    ):
        if trace is not None:
            trace.steps.append(
                "Answer returned without retrieval: a medicine could not be resolved."
            )
        return "\n".join(answer.message for answer in rule_answers)
    if documents is None:
        if agent_mode:
            from src.agent import plan_and_search_documents

            search_query, documents = plan_and_search_documents(question, mode)
            if trace is not None:
                trace.tool_calls.append({
                    "tool": "search_documents",
                    "input": search_query,
                    "output": f"{len(documents)} passage(s) returned",
                    "status": "success",
                })
                trace.steps.append(
                    f"Agent selected search_documents and retrieved "
                    f"{len(documents)} passage(s)."
                )
        else:
            documents = retrieve_documents(
                question,
                mode=mode,
                bm25_weight=bm25_weight,
            )
        if trace is not None and not agent_mode:
            trace.steps.append(
                f"Retrieved {len(documents)} document(s) using {mode} search."
            )
    elif trace is not None:
        trace.steps.append(
            f"Using {len(documents)} document(s) supplied by the caller."
        )
    if trace is not None:
        trace.retrieved_documents.extend(documents)
    answer_documents = _prioritize_documents(documents)
    if trace is not None and documents:
        trace.steps.append(
            "Prioritized source context: "
            + ", ".join(document.title for document in answer_documents)
            + "."
        )
    rule_context = ""
    rule_documents: list[SourceDocument] = []
    if rule_answers:
        rule_context, rule_documents = _rule_evidence(rule_answers)
        if trace is not None:
            trace.steps.append(
                "Prepared graph evidence: "
                + ", ".join(answer.status for answer in rule_answers)
                + "."
            )
    all_documents = list(documents) + rule_documents
    if not documents and not any(answer.findings for answer in rule_answers or ()):
        if trace is not None:
            trace.steps.append(
                "Answer returned: no local documents or graph findings were available."
            )
        return "Je ne trouve pas cette information dans les sources locales fournies."
    graph_guidance = ""
    system = (
        "Tu es un assistant pharmaceutique prudent. "
        "Tu utilises exclusivement les extraits et constats fournis, "
        "tu signales les limites et tu ne cites aucun fichier absent du "
        "contexte."
    )
    if rule_answers:
        graph_guidance = (
            "Les niveaux de gravité des constats structurés sont des résultats "
            "déterministes du graphe : ne les remplace pas et n'en déduis pas "
            "d'autres.\n"
            "Si le graphe indique qu'une information n'a pas été trouvée, "
            "précise que cela ne prouve pas l'absence de risque.\n"
        )
        system += " Les classifications déterministes du graphe font foi."
    prompt = f"""Réponds à la question uniquement à partir des sources locales ci-dessous.
    Si les sources ne contiennent pas l'information, réponds : « Je ne trouve pas
    cette information dans les sources locales fournies. » N'invente pas et ne
    complète pas avec des connaissances externes.
Cite uniquement les noms de fichiers présents dans les extraits locaux ou les
constats structurés. Utilise exactement la forme [nom_du_fichier].
Pour chaque affirmation factuelle, copie une phrase exacte des sources, sans
paraphrase, et place sa citation à la fin de la phrase. Une phrase par ligne.
Si la question porte sur les effets indésirables et que la source présente une
rubrique ou un tableau correspondant, couvre les effets pertinents de cette
rubrique, pas un seul exemple. Reproduis chaque entrée pertinente exactement
sur sa propre ligne, avec sa citation. Ne déduis pas les fréquences si la
source ne les associe pas clairement aux effets.
Si aucune phrase exacte ne répond à la question, indique-le sans compléter.
Ne généralise pas une information propre à une spécialité ou à une association
de substances à tous les médicaments contenant le même principe actif. Garde
chaque affirmation limitée au produit décrit par la source.
En cas de désaccord, applique cette priorité selon le sujet : la nomenclature
nationale pour les noms enregistrés, formes et codes ATC ; les RCP de l'ANPP
pour les informations propres à un produit et ses contre-indications ; l'ANSM
pour la classification des interactions ; la BDPM pour ses données publiques ;
puis DailyMed et DzairPharma. À pertinence égale, préfère la source de priorité
la plus haute, puis la version officielle la plus récente lorsque sa date est
indiquée. Ne confonds pas date de collecte et date de mise à jour. Si le
désaccord reste non résolu ou si aucune source n'est clairement compétente,
signale-le et cite les sources en désaccord au lieu de choisir silencieusement.
{graph_guidance}

Question : {question}

Sources locales :
{build_context(answer_documents) or "(Aucun extrait textuel local supplémentaire.)"}
"""
    adverse_effect_answer = None
    if not rule_answers:
        adverse_effect_answer = _form_adverse_effect_source_answer(
            question,
            answer_documents,
        )
    if adverse_effect_answer:
        draft_answer = adverse_effect_answer
        if trace is not None:
            trace.steps.append(
                "Returned the retrieved adverse-effects section verbatim."
            )
    else:
        draft_answer = ask(
            prompt,
            system=system,
            run=run,
            temperature=temperature,
            evidence_context=rule_context,
        )
        if trace is not None:
            trace.steps.append(
                "Generated a draft answer from the supplied local evidence."
            )
        source_answer = _form_dosage_source_answer(question, answer_documents)
        if source_answer:
            draft_answer = source_answer
            if trace is not None:
                trace.steps.append(
                    "Used exact retrieved source sentences for form and dosage."
                )
    if rule_answers:
        draft_answer = _strip_model_severity_claims(draft_answer, rule_answers)

    answer, citation_report = enforce_answer_citations(
        draft_answer,
        all_documents,
    )
    if trace is not None:
        trace.steps.append(
            "Removed unsupported citations."
            if citation_report["unsupported_citations_removed"]
            else "Citation filtering found no unsupported citations."
        )
        if citation_report["answer_blocked"]:
            trace.steps.append(
                "Blocked model claims that did not match a cited source verbatim."
            )
        if citation_report["source_sentences_recovered"]:
            trace.steps.append(
                "Replaced model wording with exact cited source sentences."
            )

    if rule_answers:
        graph_summary = _rule_summary(rule_answers, rule_documents, question)
        if citation_report["answer_blocked"] and any(
            result.findings for result in rule_answers
        ):
            model_draft_report = dict(citation_report)
            answer = f"Constats déterministes du graphe :\n{graph_summary}"
            citation_report = _verify_graph_answer(
                rule_answers,
                rule_documents,
                answer,
            )
            citation_report["model_draft_blocked"] = True
            citation_report["model_draft_report"] = model_draft_report
            if trace is not None:
                trace.steps.append(
                    "Returned deterministic graph evidence after blocking the model draft."
                )
        else:
            answer = (
                "Constats déterministes du graphe :\n"
                f"{graph_summary}"
                f"\n\nRéponse fondée sur les sources :\n{answer}"
            )
    verification = verify_citations(answer, all_documents)
    if verification["unsupported"]:
        names = ", ".join(verification["unsupported"])
        raise RuntimeError(
            f"Unverified citations remained after filtering: {names}"
        )
    if trace is not None:
        trace.citation_report.update(citation_report)
        trace.steps.append(
            "Verified the returned answer against its source and graph evidence."
        )
    return answer

