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
from src.search.bm25 import retrieve_bm25
from src.search.semantic import retrieve_semantic
from src.source_policy import source_priority
from src.verify.citations import (
    CITATION_PATTERN,
    enforce_answer_citations,
    verify_citations,
)


ROOT = Path(__file__).resolve().parents[2]
MAX_CONTEXT_CHARS = 12000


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
    selected: list[SourceDocument] = []
    selected_resources: set[str] = set()
    for candidate in candidates:
        source = candidate["source"]
        title = Path(source).name
        document = SourceDocument(
            title=title,
            content=candidate["text"],
            source=source,
            official_url=source_urls.get(title, ""),
        )
        resource_key = document.title
        if resource_key in selected_resources:
            continue
        selected_resources.add(resource_key)
        selected.append(document)
        if len(selected) == top_k:
            break
    return selected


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


def _rule_summary(
    rule_answers: Sequence[RuleAnswer],
    rule_documents: Sequence[SourceDocument],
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
                lines.append(
                    f"- Niveau déterminé par le graphe : **{label}** "
                    f"{source_reference}"
                )
            else:
                lines.append(
                    f"- Constat du graphe : {finding.passage} "
                    f"{source_reference}"
                )
    return "\n".join(lines)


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


def _remove_unverified_citations(
    answer: str,
    documents: Sequence[SourceDocument],
) -> tuple[str, bool]:
    allowed_titles = {document.title for document in documents}
    removed = False

    def keep_verified(match: re.Match[str]) -> str:
        nonlocal removed
        citation = (match.group(1) or match.group(2)).strip()
        if citation in allowed_titles:
            return match.group(0)
        removed = True
        return ""

    return CITATION_PATTERN.sub(keep_verified, answer), removed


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
        "what dose",
        "dose for me",
    )
    if any(term in normalized for term in herbal_terms + personal_medication_terms):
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
            "Je ne peux pas recommander un médicament ni confirmer qu'il convient "
            "à une personne selon ses symptômes, allergies ou traitements. "
            "Demandez conseil à un médecin ou à un pharmacien avant de prendre "
            "un médicament ou un complément."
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
        documents = retrieve_documents(
            question,
            mode=mode,
            bm25_weight=bm25_weight,
        )
        if trace is not None:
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
Ajoute au moins une citation vérifiable à chaque réponse et cite les affirmations
factuelles au plus près de leur source. N'attribue pas à une source une affirmation
qu'elle ne soutient pas.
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
    answer = ask(
        prompt,
        system=system,
        run=run,
        temperature=temperature,
        evidence_context=rule_context,
    )
    if trace is not None:
        trace.steps.append("Generated a draft answer from the supplied local evidence.")
    answer, removed_citations = _remove_unverified_citations(answer, all_documents)
    if trace is not None:
        trace.steps.append(
            "Removed unsupported citations."
            if removed_citations
            else "Citation filtering found no unsupported citations."
        )
    if rule_answers:
        answer = _strip_model_severity_claims(answer, rule_answers)
        answer = (
            "Constats déterministes du graphe :\n"
            f"{_rule_summary(rule_answers, rule_documents)}"
            f"\n\nRéponse fondée sur les sources :\n{answer}"
        )
    if removed_citations:
        answer += (
            "\n\nCertaines citations non présentes dans les sources fournies "
            "ont été retirées."
        )
    answer, citation_report = enforce_answer_citations(answer, all_documents)
    if removed_citations:
        citation_report["unsupported_citations_removed"] = True
        citation_report["ungrounded_flagged"] = True
    verification = verify_citations(answer, all_documents)
    if verification["unsupported"]:
        names = ", ".join(verification["unsupported"])
        raise RuntimeError(
            f"Unverified citations remained after filtering: {names}"
        )
    if trace is not None:
        trace.citation_report.update(citation_report)
        trace.steps.append("Verified citations against the provided evidence.")
    return answer

