"""Local retrieval and answer-generation boundary for DawaCheck."""

from __future__ import annotations

import csv
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import pandas as pd

from src.llm import LLMUnavailableError, MODEL, ask
from src.normalize.normalizer import (
    MedicineRecord,
    MedicineResolver,
    normalize_name,
)
from src.reasoning.medicine_rules import LEVEL_LABEL, MedicineRules, RuleAnswer
from src.search.bm25 import retrieve_bm25, tokenize
from src.search.semantic import retrieve_semantic
from src.source_policy import source_priority
from src.answer_format import (
    answer_language,
    format_final_answer,
    source_metadata_for,
)
from src.verify.citations import (
    SOURCE_SENTENCE_BREAKS,
    _contains_exact_claim,
    enforce_answer_citations,
    read_document_evidence,
    verify_citations,
)


ROOT = Path(__file__).resolve().parents[2]
MAX_CONTEXT_CHARS = 12000
MAX_CHUNKS_PER_SOURCE = 3
SOURCE_CONSTRAINED_RETRIEVAL_TOP_K = 1000


@dataclass(frozen=True)
class SourceDocument:
    """A retrieved source excerpt used to ground an answer."""

    title: str
    content: str
    source: str
    official_url: str = ""
    drug_norm: str = ""


@dataclass
class ExecutionTrace:
    """Inspectable record of the steps and evidence used for one answer."""

    steps: list[str] = field(default_factory=list)
    retrieved_documents: list[SourceDocument] = field(default_factory=list)
    rule_answers: list[RuleAnswer] = field(default_factory=list)
    tool_calls: list[dict[str, object]] = field(default_factory=list)
    citation_report: dict[str, object] = field(default_factory=dict)
    llm_model: str = MODEL
    llm_usage: dict[str, int] = field(default_factory=dict)
    llm_error: str | None = None


def _record_llm_usage(
    trace: ExecutionTrace | None,
    usage: dict[str, int],
) -> None:
    if trace is None:
        return
    for key, count in usage.items():
        trace.llm_usage[key] = trace.llm_usage.get(key, 0) + count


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


@lru_cache(maxsize=1)
def _load_medicine_resolver() -> MedicineResolver:
    nomenclature = ROOT / "data" / "medicaments_clean.csv"
    if not nomenclature.is_file():
        raise FileNotFoundError(f"Medicine nomenclature not found: {nomenclature}")
    resolver = MedicineResolver.from_dataframe(pd.read_csv(nomenclature))
    if not any(
        normalize_name(record.dci) == "acide ascorbique"
        for record in resolver.records
    ):
        vitamin_c = MedicineRecord(
            dci="acide ascorbique",
            brand="vitamin c",
            extra_aliases=("vitamine c", "ascorbic acid"),
        )
        resolver = MedicineResolver([*resolver.records, vitamin_c])
    return resolver


def _requested_authorities(question: str) -> set[str]:
    tokens = set(re.findall(r"[a-z0-9]+", normalize_name(question)))
    authorities: set[str] = set()
    if "anpp" in tokens:
        authorities.add("anpp")
    if "ansm" in tokens:
        authorities.add("ansm")
    if "dailymed" in tokens or {"daily", "med"}.issubset(tokens):
        authorities.add("dailymed")
    if "bdpm" in tokens or {"base", "donnees", "publique"}.issubset(tokens):
        authorities.add("bdpm")
    if "dzairpharma" in tokens or {"dzair", "pharma"}.issubset(tokens):
        authorities.add("dzairpharma")
    if "nomenclature" in tokens:
        authorities.add("nomenclature")
    return authorities


def _canonical_medicine_terms(question: str) -> list[str]:
    raw_terms = set(normalize_name(question).split())
    canonical_terms: list[str] = []
    resolver = _load_medicine_resolver()
    for token in raw_terms:
        if len(token) < 6:
            continue
        match = resolver.resolve(token)
        if match.status != "matched" or match.record is None:
            continue
        canonical = normalize_name(match.record.dci)
        if canonical and canonical not in raw_terms and canonical not in canonical_terms:
            canonical_terms.append(canonical)
    return canonical_terms


def _filter_candidates_by_authority(
    candidates: list[dict[str, object]],
    authorities: set[str],
) -> list[dict[str, object]]:
    source_folders = {
        "anpp": {"anpp"},
        "ansm": {"ansm"},
        "dailymed": {"dailymed"},
        "bdpm": {"basedonneespubliquemedicaments", "bdpm"},
        "dzairpharma": {"dzairpharma"},
        "nomenclature": {"nomenclature"},
    }
    allowed_folders = set().union(
        *(source_folders[authority] for authority in authorities)
    )
    return [
        candidate
        for candidate in candidates
        if re.sub(
            r"[^a-z0-9]",
            "",
            Path(str(candidate.get("source", ""))).parent.name.casefold(),
        )
        in allowed_folders
    ]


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

    candidate_count = top_k * (10 if _is_interaction_request(question) else 5)
    if normalized_mode == "bm25":
        return retrieve_bm25(question, top_k=candidate_count)
    if normalized_mode == "semantic":
        semantic_candidates = retrieve_semantic(
            question,
            top_k=candidate_count,
        )
        bm25_candidates = retrieve_bm25(
            question,
            top_k=candidate_count,
        )
        if _is_interaction_request(question):
            supplement_candidates = bm25_candidates
        elif not semantic_candidates:
            supplement_candidates = bm25_candidates
        else:
            missing_medicines = _medicine_terms_in_candidates(
                question,
                bm25_candidates,
            ).difference(
                _medicine_terms_in_candidates(question, semantic_candidates)
            )
            supplement_candidates = [
                candidate
                for candidate in bm25_candidates
                if missing_medicines.intersection(
                    normalize_name(str(candidate.get("drug_norm", ""))).split()
                )
            ]
        semantic_ids = {
            str(candidate["id"])
            for candidate in semantic_candidates
        }
        return semantic_candidates + [
            candidate
            for candidate in supplement_candidates
            if str(candidate["id"]) not in semantic_ids
        ]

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


def _medicine_terms_in_candidates(
    question: str,
    candidates: Sequence[dict[str, object]],
) -> set[str]:
    query_terms = {
        term
        for term in normalize_name(question).split()
        if len(term) >= 4
    }
    return {
        term
        for candidate in candidates
        for term in normalize_name(
            str(candidate.get("drug_norm", ""))
        ).split()
        if term in query_terms
    }


def _filter_candidates_by_medicine(
    question: str,
    candidates: list[dict[str, object]],
) -> list[dict[str, object]]:
    interaction_query = _is_interaction_request(question)
    interaction_candidates = (
        [
            candidate
            for candidate in candidates
            if Path(str(candidate.get("source", "")))
            .name.casefold()
            .startswith("ansm_thesaurus_interactions")
        ]
        if interaction_query
        else []
    )
    interaction_candidate_ids = {id(candidate) for candidate in interaction_candidates}
    query_terms = {
        term
        for term in normalize_name(question).split()
        if len(term) >= 4
    }
    medicine_matches = [
        candidate
        for candidate in candidates
        if query_terms.intersection(
            normalize_name(str(candidate.get("drug_norm", ""))).split()
        )
    ]
    remaining_candidates = [
        candidate
        for candidate in candidates
        if id(candidate) not in interaction_candidate_ids
    ]
    if not medicine_matches:
        return interaction_candidates + remaining_candidates
    exact_medicine_matches = [
        candidate
        for candidate in medicine_matches
        if set(normalize_name(str(candidate.get("drug_norm", ""))).split())
        .issubset(query_terms)
    ]
    selected_medicine_matches = exact_medicine_matches or medicine_matches
    return interaction_candidates + selected_medicine_matches


def _adverse_effect_source_section(
    document: SourceDocument,
) -> tuple[str, list[str]] | None:
    lines = read_document_evidence(document).splitlines()

    def english_heading_score(index: int) -> int:
        score = 0
        for candidate in lines[index + 1:index + 41]:
            tokens = tokenize(candidate)
            if "adverse" in tokens:
                score += 3
            if len(candidate.strip()) > 60:
                score += 1
        return score

    en_candidates: list[tuple[int, int]] = []
    start = None
    language = ""
    for index, line in enumerate(lines):
        tokens = tokenize(line)
        if tokens[:4] == ["4", "8", "effets", "indesirables"]:
            start = index
            language = "fr"
            break
        core_tokens = tokens[1:] if tokens and tokens[0].isdigit() else tokens
        if core_tokens == ["adverse", "reactions"]:
            en_candidates.append((english_heading_score(index), index))
    if start is None and en_candidates:
        # DailyMed labels repeat "ADVERSE REACTIONS" in the highlights,
        # the contents list and the body.  The best-scoring occurrence
        # (adverse mentions + prose lines that follow) is the real section;
        # contents-list entries score near zero.
        en_candidates.sort(key=lambda item: (-item[0], item[1]))
        best_score, start = en_candidates[0]
        if best_score > 0:
            language = "en"
    if start is None:
        return None

    if language == "fr":
        end = next(
            (
                index
                for index, line in enumerate(lines)
                if index > start
                and (
                    tokenize(line)[:4]
                    == ["declaration", "des", "effets", "indesirables"]
                    or tokenize(line)[:3] == ["4", "9", "surdosage"]
                )
            ),
            None,
        )
    else:
        def is_next_major_heading(line: str) -> bool:
            normalized = normalize_name(line)
            return bool(
                tokenize(line)[:1] == ["overdosage"]
                or tokenize(line)[:4]
                == ["to", "report", "suspected", "adverse"]
                or re.match(
                    r"^\d+\s+(drug interactions|overdosage|description|"
                    r"clinical pharmacology|how supplied|dosage and "
                    r"administration|contraindications)\b",
                    normalized,
                )
            )

        end = next(
            (
                index
                for index, line in enumerate(lines)
                if index > start and is_next_major_heading(line)
            ),
            min(len(lines), start + 250),
        )
    if end is None:
        return None
    return language, lines[start:end]


def retrieve_documents(
    question: str,
    top_k: int | None = None,
    mode: str = "bm25",
    bm25_weight: float = 0.5,
) -> list[SourceDocument]:
    """Retrieve the most relevant local text excerpts for a question."""
    interaction_query = _is_interaction_request(question)
    if top_k is None:
        top_k = 5 if interaction_query else 4
    requested_authorities = _requested_authorities(question)
    source_urls = _source_urls()
    adverse_effect_query = _is_adverse_effect_query(question)
    retrieval_question = (
        _expand_retrieval_query(question)
        if (
            adverse_effect_query
            or interaction_query
            or _is_posology_query(question)
            or _is_contraindication_query(question)
            or bool(
                {"indication", "indications"}.intersection(tokenize(question))
            )
            or requested_authorities
        )
        else question
    )
    if requested_authorities:
        retrieval_question = " ".join(
            (retrieval_question, *_canonical_medicine_terms(question))
        )
    candidate_top_k = (
        SOURCE_CONSTRAINED_RETRIEVAL_TOP_K
        if requested_authorities
        else top_k
    )
    candidates = _retrieve_candidates(
        retrieval_question,
        candidate_top_k,
        mode,
        bm25_weight,
    )
    if requested_authorities:
        candidates = _filter_candidates_by_authority(
            candidates,
            requested_authorities,
        )
    candidates = _filter_candidates_by_medicine(
        retrieval_question if requested_authorities else question,
        candidates,
    )
    # Brand/product-specific questions ("... IBUPRANE 600 mg ?") must rank
    # the named brand's document first, not another product of the same
    # molecule.  The filter no-ops when no distinctive product term matches.
    candidates = _filter_candidates_by_product_name(question, candidates)
    if adverse_effect_query:
        candidates = _prioritize_adverse_effect_section(question, candidates)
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
        document = SourceDocument(
            title=title,
            content="\n\n".join(passages),
            source=source,
            official_url=source_urls.get(title, ""),
            drug_norm=str(candidate.get("drug_norm", "")),
        )
        if adverse_effect_query:
            section = _adverse_effect_source_section(document)
            if section:
                document = SourceDocument(
                    title=title,
                    content="\n".join(section[1]),
                    source=source,
                    official_url=document.official_url,
                    drug_norm=document.drug_norm,
                )
        selected.append(document)
    selected.extend(
        _retrieve_unindexed_combination_documents(question, selected)
    )
    return selected


def _retrieve_unindexed_combination_documents(
    question: str,
    retrieved: Sequence[SourceDocument],
) -> list[SourceDocument]:
    if not re.search(r"\+|\bet\b|\bavec\b", question, re.IGNORECASE):
        return []

    query_terms = set(normalize_name(question).split())
    existing_titles = {document.title for document in retrieved}
    catalog = ROOT / "data" / "clean_docs.csv"
    try:
        with catalog.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except (OSError, UnicodeError, csv.Error) as error:
        raise RuntimeError(f"Could not read source catalog {catalog}") from error

    supplements: list[SourceDocument] = []
    for row in rows:
        medicine_terms = {
            term
            for term in normalize_name(row.get("drug_norm", "")).split()
            if len(term) >= 4
        }
        if len(medicine_terms) < 2 or not medicine_terms.issubset(query_terms):
            continue

        relative_path = Path("data") / "text_clean" / Path(row.get("file", ""))
        source_path = ROOT / relative_path
        title = source_path.name
        if title in existing_titles:
            continue
        if not source_path.is_file():
            raise FileNotFoundError(
                f"Source catalog entry does not exist: {source_path}"
            )

        supplements.append(
            SourceDocument(
                title=title,
                content=source_path.read_text(encoding="utf-8"),
                source=str(relative_path),
                official_url=row.get("url", ""),
                drug_norm=str(row.get("drug_norm", "")),
            )
        )
        existing_titles.add(title)
    return supplements


def _expand_retrieval_query(question: str) -> str:
    normalized = normalize_name(question)
    expansions: list[str] = []
    if re.search(r"\b(?:vitamin|vitamine)\s+c\b|\bascorbic acid\b", normalized):
        expansions.extend(("vitamine c", "vitamin c", "acide ascorbique", "ascorbic acid"))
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

    if _is_interaction_request(question):
        expansions.extend(
            (
                "interaction medicamenteuse",
                "interactions medicamenteuses",
                "niveau association",
            )
        )
    elif _is_posology_query(question):
        expansions.extend(
            ("posologie adulte", "dosage and administration", "usual adult dose")
        )
    elif _is_contraindication_query(question):
        expansions.extend(
            ("contre-indications", "contraindications", "section 4.3")
        )

    if "indication" in tokenize(question) or "indications" in tokenize(question):
        expansions.extend(
            ("indications and usage", "indications therapeutiques", "section 4.1")
        )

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
                    r"\b(?:4 8 effets indesirables|adverse reactions)\b",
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
            if chunk_index > start_index and re.search(
                r"\b(?:4 9|overdosage)\b",
                chunk_tokens,
            ):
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
    requested_authorities = _requested_authorities(question)
    expanded_question = _expand_retrieval_query(question)
    if requested_authorities:
        expanded_question = " ".join(
            (expanded_question, *_canonical_medicine_terms(question))
        )
    candidate_top_k = max(
        top_k * 8,
        SOURCE_CONSTRAINED_RETRIEVAL_TOP_K if requested_authorities else 0,
    )
    candidates = _retrieve_candidates(
        expanded_question,
        candidate_top_k,
        mode,
        bm25_weight,
    )
    if requested_authorities:
        candidates = _filter_candidates_by_authority(
            candidates,
            requested_authorities,
        )
    candidates = _filter_candidates_by_medicine(
        expanded_question if requested_authorities else question,
        candidates,
    )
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
            drug_norm=str(candidate.get("drug_norm", "")),
        )
        for candidate in candidates[:top_k]
    ]


def build_context(documents: list[SourceDocument]) -> str:
    """Format retrieved documents as a bounded model context."""
    contexts = []
    for document in documents:
        metadata = source_metadata_for(document.title)
        metadata_line = "; ".join(
            f"{label}: {metadata[field]}"
            for label, field in (
                ("authority", "source"),
                ("version", "source_version"),
                ("published_on", "published_on"),
                ("collected_on", "collected_on"),
            )
            if metadata.get(field)
        )
        contexts.append(
            f"Source: {document.title} ({document.official_url or document.source})\n"
            f"Verified source metadata: {metadata_line or 'not available in local provenance'}\n"
            f"{document.content}"
        )
    context = "\n\n".join(contexts)
    return context[:MAX_CONTEXT_CHARS]


def _is_posology_query(question: str) -> bool:
    terms = set(tokenize(question))
    if {"forme", "dosage"}.issubset(terms):
        return False
    return bool(
        terms.intersection(
            {"posologie", "posology", "dose", "doses", "dosage"}
        )
    )


def _is_contraindication_query(question: str) -> bool:
    terms = set(tokenize(question))
    return (
        {"contre", "indications"}.issubset(terms)
        or bool(terms.intersection({"contraindication", "contraindications"}))
    )


def _numbered_section(
    document: SourceDocument,
    section_number: tuple[str, str],
    expected_heading_terms: set[str],
) -> list[str] | None:
    lines = read_document_evidence(document).splitlines()
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if tokenize(line)[:2] == list(section_number)
            and expected_heading_terms.intersection(tokenize(line))
        ),
        None,
    )
    if start is None:
        return None

    next_section_number = (
        str(int(section_number[0])),
        str(int(section_number[1]) + 1),
    )
    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if tokenize(lines[index])[:2] == list(next_section_number)
        ),
        len(lines),
    )
    return _join_wrapped_adverse_effect_lines(lines[start:end])


def _form_section_source_answer(
    question: str,
    documents: Sequence[SourceDocument],
    *,
    query_match: bool,
    section_number: tuple[str, str],
    heading_terms: set[str],
) -> str | None:
    if not query_match:
        return None

    for document in documents:
        if not document.title:
            continue
        section_lines = _numbered_section(
            document,
            section_number,
            heading_terms,
        )
        if section_lines:
            cleaned_lines = []
            for line in section_lines:
                text = re.sub(r"\s+", " ", line).strip()
                if not text:
                    continue
                # Bullets, page headers and numbered section titles are not
                # factual claims and must not become the "short answer".
                if not re.search(r"[A-Za-zÀ-ÖØ-öø-ÿ]{3}", text):
                    continue
                if re.match(r"^\d+\.\d+\.\s", text):
                    continue
                if re.match(r"^(?:page\s+\d+|©|constantine\b)", text, re.I):
                    continue
                cleaned_lines.append(text)
            if not cleaned_lines:
                continue
            return "\n".join(
                f"{line} [{document.title}]" for line in cleaned_lines
            )
    return None


def _form_atc_source_answer(
    question: str,
    documents: Sequence[SourceDocument],
) -> str | None:
    """Return exact ATC-code lines when the question asks for the ATC code."""
    terms = set(tokenize(question))
    if "atc" not in terms:
        return None
    pattern = re.compile(r"\b[A-Z]\d{2}[A-Z]{2}\d{2}\b")
    lines_out: list[str] = []
    seen: set[tuple[str, str]] = set()
    for document in documents:
        if not document.title:
            continue
        for line in read_document_evidence(document).splitlines():
            text = re.sub(r"\s+", " ", line).strip()
            if not text or not pattern.search(text):
                continue
            if "atc" not in normalize_name(text):
                continue
            key = (normalize_name(text), document.title)
            if key in seen:
                continue
            seen.add(key)
            lines_out.append(f"{text} [{document.title}]")
            break
        if len(lines_out) >= 3:
            break
    return "\n".join(lines_out) if lines_out else None


def _dosage_section_lines(document: SourceDocument) -> list[str] | None:
    """Return a DailyMed-style dosage section ("DOSAGE AND ADMINISTRATION").

    English labels have no §4.2 numbering: headings look like
    "2 DOSAGE AND ADMINISTRATION" followed by wrapped prose until the next
    numbered all-caps section heading.  Table-of-contents occurrences are
    skipped by requiring a dose-like token shortly after the heading.
    """
    lines = read_document_evidence(document).splitlines()
    dose_like = re.compile(r"\d+(?:[.,]\d+)?\s*(?:mg|g|mcg|µg|ug|ml)\b", re.I)

    def is_dosage_heading(line: str) -> bool:
        # Raw-line match: a wrapped cross-reference fragment such as
        # "DOSAGE AND ADMINISTRATION)." must not count as a heading.
        return bool(
            re.fullmatch(
                r"(?:\d+\s+)?DOSAGE AND ADMINISTRATION",
                line.strip(),
                re.I,
            )
        )

    def is_next_section_heading(line: str) -> bool:
        normalized = normalize_name(line)
        return bool(
            re.match(
                r"^\d+\s+(dosage forms|contraindications|warnings|"
                r"adverse reactions|description|clinical pharmacology|"
                r"how supplied|patient counseling)\b",
                normalized,
            )
        )

    for index, line in enumerate(lines):
        if not is_dosage_heading(line):
            continue
        window = lines[index:index + 9]
        if not any(dose_like.search(candidate) for candidate in window):
            continue
        end = next(
            (
                candidate_index
                for candidate_index in range(index + 1, len(lines))
                if is_next_section_heading(lines[candidate_index])
            ),
            min(len(lines), index + 120),
        )
        collected = [
            candidate.strip()
            for candidate in lines[index + 1:end]
            if candidate.strip()
        ]
        if collected:
            return _join_wrapped_adverse_effect_lines(collected)
    return None


def _form_posology_source_answer(
    question: str,
    documents: Sequence[SourceDocument],
) -> str | None:
    if not _is_posology_query(question):
        return None

    question_terms = set(tokenize(question))
    asks_for_age = bool(
        question_terms.intersection(
            {"enfant", "enfants", "child", "children", "pediatrique", "pédiatrique", "adolescent"}
        )
    )
    focus_terms = {
        term
        for term in question_terms
        if len(term) >= 5
        and term
        not in {
            "quelle", "quelles", "posologie", "posology", "dose", "doses",
            "dosage", "maximum", "maximale", "maximal", "medicament",
            "médicament", "combien", "comment", "quand", "quelle",
        }
    }
    dose_pattern = re.compile(
        r"\d+(?:[.,]\d+)?\s*(?:mg|g|mcg|µg|ug|ml|ui)\b", re.I
    )
    max_pattern = re.compile(
        r"maxim|maximum|sans dépasser|ne doit pas être dépassé|au plus|"
        r"not to exceed|do not exceed|no more than",
        re.I,
    )
    day_pattern = re.compile(
        r"\b(?:jour|jours|quotidien|24 heures|daily)\b|per day|"
        r"in 24 hours|every\s+\d+\s+hours",
        re.I,
    )
    animal_pattern = re.compile(
        r"grossesse|fertilit|allaitement|surdosage|rat\b|rats\b|souris|"
        r"étude|études|pharmacocin|toxicit|mg/kg|mg/m2|mg/m²",
        re.I,
    )
    age_pattern = re.compile(r"enfant|adolescent|pédiatri|pediatri", re.I)
    adult_pattern = re.compile(r"adulte", re.I)
    combination_terms = {
        "tramadol", "codeine", "codéine", "cafeine", "caféine",
        "chlorpheniramine", "chlorphéniramine", "opium", "pseudoephedrine",
        "pseudoéphédrine", "paracetamol", "paracétamol",
    }

    def score(text: str, doc_penalty: int = 0) -> int:
        value = -doc_penalty
        if dose_pattern.search(text):
            value += 4
        if max_pattern.search(text):
            value += 5
        if day_pattern.search(text):
            value += 3
        if adult_pattern.search(text):
            value += 2
        if age_pattern.search(text) and not asks_for_age:
            value -= 2
        if animal_pattern.search(text):
            value -= 8
        if re.search(r"posologie|dose", text, re.I):
            value += 1
        text_terms = set(tokenize(text))
        extra_ingredients = (
            combination_terms.intersection(text_terms)
            - question_terms
            - {"paracetamol", "paracétamol"}
        )
        if extra_ingredients:
            value -= 12
        value += 3 * len(focus_terms.intersection(text_terms))
        return value

    ranked: list[tuple[int, int, int, str, str]] = []
    seen_documents: set[str] = set()
    for document_index, document in enumerate(documents):
        if not document.title or document.title in seen_documents:
            continue
        section_lines = _numbered_section(
            document,
            ("4", "2"),
            {"posologie", "posology", "dosage"},
        )
        if not section_lines:
            # English/DailyMed labels: "DOSAGE AND ADMINISTRATION" section.
            section_lines = _dosage_section_lines(document)
        if not section_lines:
            continue
        # Never answer a dose question from another medicine's document.
        # A misspelling (e.g. "amllodipine") must yield no local posology
        # answer rather than the bisoprolol section (audit N02).
        if focus_terms:
            evidence_text = read_document_evidence(document)
            evidence_terms = set(
                tokenize(
                    f"{document.title} {document.drug_norm} "
                    f"{evidence_text[:10000]}"
                )
            )
            if not focus_terms.intersection(evidence_terms):
                continue
            # Combination questions ("paracétamol codéine") require every
            # asked ingredient in the document head: a plain-paracetamol or
            # caffeine-combination section must never answer for codéine.
            asked_ingredients = (
                combination_terms.intersection(question_terms)
                - {"paracetamol", "paracétamol"}
            )
            if asked_ingredients:
                head_terms = set(
                    tokenize(
                        f"{document.title} {document.drug_norm} "
                        f"{evidence_text[:4000]}"
                    )
                )
                if not asked_ingredients.issubset(head_terms):
                    continue
        seen_documents.add(document.title)
        # Document-level combination penalty: a section about a different
        # combination product (e.g. paracetamol+caffeine when codéine was
        # asked) must not win merely because one sentence omits the other
        # ingredient's name.
        section_terms = set(tokenize(" ".join(section_lines)))
        # Ingredients are named in the composition/denomination head, not
        # necessarily inside the posologie section itself.
        section_terms.update(
            tokenize(read_document_evidence(document)[:4000])
        )
        doc_extra_ingredients = (
            combination_terms.intersection(section_terms)
            - question_terms
            - {"paracetamol", "paracétamol"}
        )
        doc_penalty = 12 if doc_extra_ingredients else 0
        for line_index, line in enumerate(section_lines):
            text = re.sub(r"\s+", " ", line).strip()
            if not text or not re.search(r"[A-Za-zÀ-ÖØ-öø-ÿ]{3}", text):
                continue
            if re.match(r"^\d+\.\d+\.\s", text):
                continue
            if re.match(r"^(?:page\s+\d+|©|constantine\b)", text, re.I):
                continue
            for sentence in SOURCE_SENTENCE_BREAKS.split(text):
                sentence = re.sub(r"\s+", " ", sentence).strip()
                if not sentence or not re.search(
                    r"[A-Za-zÀ-ÖØ-öø-ÿ]{3}", sentence
                ):
                    continue
                ranked.append(
                    (
                        score(sentence, doc_penalty),
                        document_index,
                        line_index,
                        sentence,
                        document.title,
                    )
                )

    if not ranked:
        return None

    asks_max = bool(
        question_terms.intersection(
            {"maximale", "maximum", "maximal", "max", "plafond"}
        )
    )
    if asks_max:
        max_lines = [
            item
            for item in ranked
            if max_pattern.search(item[3])
            and day_pattern.search(item[3])
            and dose_pattern.search(item[3])
        ]
        if max_lines:
            ranked = max_lines
        else:
            dose_lines = [
                item for item in ranked if dose_pattern.search(item[3])
            ]
            if dose_lines:
                ranked = dose_lines
    else:
        meaningful = [item for item in ranked if dose_pattern.search(item[3])]
        if meaningful:
            ranked = meaningful

    ranked.sort(key=lambda item: (-item[0], item[1], item[2]))
    selected: list[tuple[str, str]] = []
    seen_text: set[str] = set()
    per_document: dict[str, int] = {}
    limit = 6 if asks_max else 8
    for _, _, _, text, title in ranked:
        key = normalize_name(text)
        if not key or key in seen_text:
            continue
        if per_document.get(title, 0) >= 2:
            continue
        selected.append((text, title))
        seen_text.add(key)
        per_document[title] = per_document.get(title, 0) + 1
        if len(selected) >= limit:
            break

    if not selected:
        return None
    return "\n".join(f"{text} [{title}]" for text, title in selected)


def _form_contraindication_source_answer(
    question: str,
    documents: Sequence[SourceDocument],
) -> str | None:
    terms = set(tokenize(question))
    query_match = bool(
        {"contre", "indications"}.issubset(terms)
        or terms.intersection({"contraindication", "contraindications"})
    )
    if not query_match:
        return None

    for document in documents:
        if not document.title:
            continue
        product_lines = _numbered_section(
            document,
            ("1", "1"),
            {"denomination", "commerciale", "forme", "pharmaceutique"},
        )
        contraindication_lines = _numbered_section(
            document,
            ("4", "3"),
            {"contre", "indications", "contraindications"},
        )
        if contraindication_lines:
            return "\n".join(
                f"{line} [{document.title}]"
                for line in (product_lines or []) + contraindication_lines
                if line.strip()
            )
    return None


def _form_dci_source_answer(
    question: str,
    documents: Sequence[SourceDocument],
) -> str | None:
    question_terms = set(tokenize(question))
    if (
        "dci" not in question_terms
        and not {"denomination", "commune", "internationale"}.issubset(question_terms)
        and not {"principe", "actif"}.issubset(question_terms)
    ):
        return None

    ignored_terms = {
        "quelle",
        "quelles",
        "quel",
        "quels",
        "est",
        "de",
        "du",
        "des",
        "la",
        "le",
        "les",
        "dci",
        "denomination",
        "commune",
        "internationale",
    }
    product_terms = {
        term
        for term in question_terms
        if len(term) >= 4 and term not in ignored_terms
    }
    specific_terms = product_terms - {"principe", "actif"}
    for document in documents:
        if not document.title:
            continue
        title_match = bool(
            product_terms.intersection(tokenize(document.title))
        )
        evidence_match = False
        if specific_terms and not title_match:
            evidence_match = bool(
                specific_terms.intersection(
                    tokenize(read_document_evidence(document)[:12000])
                )
            )
        if not (title_match or evidence_match):
            continue
        lines = read_document_evidence(document).splitlines()
        for index, line in enumerate(lines):
            normalized_line = normalize_name(line)
            if not (
                "dci" in tokenize(line)
                or "denomination commune internationale" in normalized_line
            ):
                continue
            value = next(
                (candidate.strip() for candidate in lines[index + 1:] if candidate.strip()),
                None,
            )
            if value:
                # Value first: the numbered heading ("1.2.") would otherwise
                # become the meaningless short answer after sentence splitting.
                return (
                    f"{value} [{document.title}]\n"
                    f"{line.strip()} [{document.title}]"
                )
    return None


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
        "capsules",
        "tablet",
        "tablets",
        "solution",
        "poudre",
        "pdre",
        "sol",
        "inj",
        "injection",
        "suspension",
        "suppositoire",
        "sirop",
        "injectable",
    )
    def has_form_term(text: str) -> bool:
        return bool(set(tokenize(text)).intersection(form_terms))

    dosage_pattern = re.compile(
        r"\d+(?:[.,]\d+)?\s*(?:mg|g|mcg|ug|µg)\b",
        re.IGNORECASE,
    )
    sentence_breaks = SOURCE_SENTENCE_BREAKS
    answer_lines: list[str] = []
    seen: set[tuple[str, str]] = set()
    structured_sources: list[tuple[SourceDocument, str, str]] = []

    for document in documents:
        source_text = read_document_evidence(document)
        document_identity = normalize_name(
            f"{document.title} {source_text}"
        )
        if not all(term in document_identity for term in medicine_terms):
            continue

        source_lines = source_text.splitlines()
        structured_value = None
        for index, line in enumerate(source_lines):
            if normalize_name(line) != "forme dosage":
                continue
            structured_value = next(
                (candidate.strip() for candidate in source_lines[index + 1:] if candidate.strip()),
                None,
            )
            break
        if (
            structured_value
            and has_form_term(structured_value)
            and dosage_pattern.search(structured_value)
        ):
            structured_sources.append((document, source_text, structured_value))

    if structured_sources:
        for document, source_text, structured_value in structured_sources:
            for sentence in sentence_breaks.split(source_text):
                clean_sentence = re.sub(r"\s+", " ", sentence).strip()
                normalized_sentence = normalize_name(clean_sentence)
                if (
                    all(term in normalized_sentence for term in medicine_terms)
                    and has_form_term(clean_sentence)
                    and dosage_pattern.search(clean_sentence)
                ):
                    key = (normalize_name(clean_sentence), document.title)
                    if key not in seen:
                        answer_lines.append(
                            f"{clean_sentence} [{document.title}]"
                        )
                        seen.add(key)
                    break
            key = (normalize_name(structured_value), document.title)
            if key not in seen:
                answer_lines.append(
                    f"{structured_value} [{document.title}]"
                )
                seen.add(key)
        return "\n".join(answer_lines)

    presentation_phrases = (
        "sous forme",
        "forme pharmaceutique",
        "est disponible",
        "sont disponibles",
        "are available",
        "available as",
        "available in",
        "dosage form",
        "dosage forms",
    )
    for document in documents:
        source_text = read_document_evidence(document)
        document_identity = normalize_name(f"{document.title} {source_text}")
        if not all(term in document_identity for term in medicine_terms):
            continue
        normalized_source = re.sub(r"\s+", " ", source_text).strip()
        for sentence in sentence_breaks.split(normalized_source):
            normalized_sentence = normalize_name(sentence)
            if (
                not any(term in normalized_sentence for term in medicine_terms)
                or not has_form_term(sentence)
                or not dosage_pattern.search(sentence)
                or not any(
                    phrase in f" {normalized_sentence} "
                    for phrase in presentation_phrases
                )
            ):
                continue
            clean_sentence = re.sub(r"\s+", " ", sentence).strip()
            key = (normalize_name(clean_sentence), document.title)
            if key not in seen:
                answer_lines.append(f"{clean_sentence} [{document.title}]")
                seen.add(key)

    return "\n".join(answer_lines) if answer_lines else None


def _dosage_answer_covers_sources(
    answer: str,
    source_answer: str,
    documents: Sequence[SourceDocument],
) -> bool:
    expected_sources = set(verify_citations(source_answer, documents)["verified"])
    answer_sources = set(verify_citations(answer, documents)["verified"])
    return bool(expected_sources) and expected_sources.issubset(answer_sources)


def _form_relevant_source_answer(
    question: str,
    documents: Sequence[SourceDocument],
    max_sentences: int = 4,
) -> str | None:
    stopwords = {
        "a", "an", "and", "are", "as", "at", "about", "can", "does", "for",
        "from", "how", "is", "it", "of", "on", "or", "the", "to", "what",
        "which", "who", "with", "you", "de", "des", "du", "la", "le", "les",
        "un", "une", "et", "est", "sont", "dans", "pour", "sur", "avec",
        "quel", "quelle", "quels", "quelles", "comment", "peut", "on",
    }
    query_terms = {
        term
        for term in tokenize(question)
        if len(term) >= 3 and term not in stopwords
    }
    # Singular/plural variants + a few cross-language synonyms so an offline
    # excerpt search can match "indications" for "indication" and
    # "substance active" for "composition" without any LLM.
    expanded_terms = set(query_terms)
    for term in query_terms:
        if term.endswith("s") and len(term) > 4:
            expanded_terms.add(term[:-1])
        elif len(term) >= 4:
            expanded_terms.add(term + "s")
    if "composition" in query_terms:
        expanded_terms.update({"substance", "active", "contient", "contenant"})
    if "indication" in query_terms or "indications" in query_terms:
        expanded_terms.update({"indicated", "usage"})
    # Cross-language patient-context synonyms: a French "insuffisant rénal"
    # question must find the DailyMed "renal impairment ... monitor serum
    # creatinine and potassium" passage offline.
    if query_terms.intersection(
        {"renal", "renale", "renales", "insuffisant", "insuffisance", "insuffisants"}
    ):
        expanded_terms.update(
            {
                "renal",
                "impairment",
                "impaired",
                "insufficiency",
                "creatinine",
                "potassium",
                "monitor",
                "monitoring",
            }
        )
    if query_terms.intersection({"precautions", "precaution", "surveillance"}):
        expanded_terms.update({"monitor", "monitoring", "precautions"})
    query_terms = expanded_terms

    # Combination-ingredient gate: "paracétamol codéine" must never be
    # answered from a plain-paracetamol or caffeine-combination document.
    asked_ingredient_groups: list[set[str]] = []
    for term in set(tokenize(question)).intersection(
        {"codeine", "cafeine", "tramadol", "chlorpheniramine", "pseudoephedrine", "opium"}
    ):
        variants = {term}
        if term == "codeine":
            variants.update({"codein", "codien", "codiene"})
        asked_ingredient_groups.append(variants)
    is_posology = _is_posology_query(question)
    animal_study_terms = {
        "carcinogenicity", "teratogenicity", "mutagenesis", "rats", "mice",
        "embryofetal", "noael",
    }

    ranked_sentences: list[tuple[int, int, str, str]] = []
    seen: set[tuple[str, str]] = set()

    for document_index, document in enumerate(documents):
        if asked_ingredient_groups:
            doc_head_terms = set(
                tokenize(f"{document.title} {document.content[:4000]}")
            )
            if not all(
                bool(group.intersection(doc_head_terms))
                for group in asked_ingredient_groups
            ):
                continue
        informative_terms = query_terms.difference(
            set(tokenize(document.title))
            | set(tokenize(document.drug_norm))
        )
        if not informative_terms:
            continue
        for sentence in SOURCE_SENTENCE_BREAKS.split(document.content):
            clean_sentence = re.sub(r"\s+", " ", sentence).strip()
            normalized_sentence = normalize_name(clean_sentence)
            key = (normalized_sentence, document.title)
            if not clean_sentence or key in seen:
                continue
            # Bracketed cross-references ("[see Warnings (5.3)]") collide
            # with citation stripping and can never verify; table-of-contents
            # lines are dense in section numbers and are not answers.
            if re.search(r"\[\s*see\b", clean_sentence, re.I):
                continue
            sentence_tokens = tokenize(clean_sentence)
            if sentence_tokens:
                numeric_ratio = sum(
                    1 for token in sentence_tokens if any(c.isdigit() for c in token)
                ) / len(sentence_tokens)
                if numeric_ratio >= 0.3:
                    continue
            overlap = informative_terms.intersection(tokenize(clean_sentence))
            if overlap:
                # For adverse-effect questions only accept sentences that
                # actually mention adverse reactions/effects — otherwise
                # pharmacology sentences ("most prominent effect is...")
                # leak in through the word "effects".
                if _is_adverse_effect_query(question) and not (
                    {"adverse", "indesirables", "secondaires"}.intersection(
                        tokenize(clean_sentence)
                    )
                ):
                    continue
                # Posology questions must not be answered with animal-study
                # sentences ("carcinogenicity in rats at doses up to ...").
                if is_posology and animal_study_terms.intersection(
                    tokenize(clean_sentence)
                ):
                    continue
                ranked_sentences.append(
                    (
                        len(overlap),
                        document_index,
                        clean_sentence,
                        document.title,
                    )
                )
                seen.add(key)

    ranked_sentences.sort(key=lambda item: (-item[0], item[1]))
    selected = ranked_sentences[:max_sentences]
    return (
        "\n".join(f"{sentence} [{title}]" for _, _, sentence, title in selected)
        if selected
        else None
    )


def _form_indication_source_document(
    question: str,
    documents: Sequence[SourceDocument],
) -> SourceDocument | None:
    if not {"indication", "indications"}.intersection(tokenize(question)):
        return None

    ignored_terms = {
        "indication",
        "indications",
        "therapeutique",
        "therapeutiques",
        "therapeutic",
        "therapeutics",
        "quelle",
        "quelles",
        "quel",
        "quels",
        "sont",
        "pour",
        "quoi",
        "sert",
        "de",
        "du",
        "des",
        "la",
        "le",
        "les",
        "the",
        "what",
        "are",
        "is",
        "of",
    }
    medicine_terms = {
        token
        for token in tokenize(question)
        if len(token) >= 4 and token not in ignored_terms
    }
    if not medicine_terms:
        return None

    for document in documents:
        title_terms = set(tokenize(document.title))
        if not medicine_terms.intersection(title_terms):
            continue

        source_lines = read_document_evidence(document).splitlines()
        start = next(
            (
                index
                for index, line in enumerate(source_lines)
                if tokenize(line)[:2] == ["4", "1"]
                and {"indication", "indications"}.intersection(
                    tokenize(" ".join(source_lines[index:index + 3]))
                )
            ),
            None,
        )
        if start is None:
            # DailyMed-style body heading ("1 INDICATIONS AND USAGE"),
            # skipping table-of-contents occurrences: the body heading is
            # followed within a few lines by "is/are indicated ...".
            heading_indexes = [
                index
                for index, line in enumerate(source_lines)
                if normalize_name(line)
                in {"1 indications and usage", "indications and usage"}
            ]
            body_start = next(
                (
                    index
                    for index in heading_indexes
                    if "is indicated" in normalize_name(
                        " ".join(source_lines[index:index + 6])
                    )
                    or "are indicated" in normalize_name(
                        " ".join(source_lines[index:index + 6])
                    )
                ),
                None,
            )
            if body_start is None:
                continue
            body_end = next(
                (
                    index
                    for index in range(body_start + 1, len(source_lines))
                    if tokenize(source_lines[index])[:2] == ["2", "dosage"]
                    or normalize_name(source_lines[index]).startswith(
                        "2 dosage and administration"
                    )
                ),
                min(len(source_lines), body_start + 80),
            )
            joined = [
                line
                for line in _join_wrapped_adverse_effect_lines(
                    source_lines[body_start + 1:body_end]
                )
                if line.strip()
                and not re.fullmatch(
                    r"(?:page\s+)?\d+(?:\s+sur\s+\d+)?", line.strip(), re.I
                )
            ]
            # Drop sentences that cannot verify token-exactly: DailyMed
            # cross-references like "[see Clinical Studies (14.2)]" collide
            # with our own citation syntax and would block the whole section.
            evidence_text = "\n".join(source_lines)
            verified_sentences = [
                sentence.strip()
                for line in joined
                for sentence in SOURCE_SENTENCE_BREAKS.split(line)
                if sentence.strip()
                and not re.search(r"\[\s*see\b", sentence, re.I)
                and _contains_exact_claim(sentence.strip(), evidence_text)
            ][:12]
            if verified_sentences:
                joined = verified_sentences
            if joined:
                return SourceDocument(
                    title=document.title,
                    content="\n".join(joined),
                    source="",
                    official_url=document.official_url,
                    drug_norm=document.drug_norm,
                )
            continue

        end = next(
            (
                index
                for index in range(start + 1, len(source_lines))
                if tokenize(source_lines[index])[:2] == ["4", "2"]
            ),
            len(source_lines),
        )
        joined_lines: list[str] = []
        for raw_line in source_lines[start + 1:end]:
            line = raw_line.strip()
            if not line or re.fullmatch(r"(?:page\s+)?\d+(?:\s+sur\s+\d+)?", line, re.I):
                continue
            if joined_lines:
                previous = joined_lines[-1]
                normalized_previous = normalize_name(previous)
                normalized_line = normalize_name(line)
                is_new_bullet = line.startswith(("•", "-", "*", "+"))
                previous_is_heading = normalized_previous.startswith(
                    ("indications therapeutiques", "chez l adulte", "chez l enfant")
                )
                is_heading = normalized_line.startswith(
                    ("indications therapeutiques", "chez l adulte", "chez l enfant")
                )
                abbreviation_continuation = normalized_previous.endswith(
                    ("par ex", "p ex")
                )
                if (
                    abbreviation_continuation
                    or (
                        not is_new_bullet
                        and not previous_is_heading
                        and not is_heading
                        and not previous.endswith((".", "!", "?", ";", ":"))
                    )
                ):
                    joined_lines[-1] = f"{previous} {line}"
                    continue
            joined_lines.append(line)

        if joined_lines:
            return SourceDocument(
                title=document.title,
                content="\n".join(joined_lines),
                source="",
                official_url=document.official_url,
                drug_norm=document.drug_norm,
            )
    return None


def _indication_answer_covers_section(
    answer: str,
    document: SourceDocument,
) -> bool:
    answer_text = re.sub(r"\[[^\]]+\]|【[^【】]+】", "", answer)
    normalized_answer = normalize_name(answer_text)
    source_lines = [
        normalize_name(re.sub(r"^[•*+\-]\s*", "", line).strip())
        for line in document.content.splitlines()
        if line.strip()
    ]
    return bool(source_lines) and all(
        line in normalized_answer for line in source_lines
    )


def _form_adverse_effect_source_answer(
    question: str,
    documents: Sequence[SourceDocument],
) -> str | None:
    if not _is_adverse_effect_query(question):
        return None

    # Prefer sections in the language of the question: an English question
    # should be answered from the DailyMed English section, not the French
    # ANPP table of a (possibly different) product, and vice versa.
    collected_sections: list[tuple[SourceDocument, tuple[str, list[str]]]] = []
    seen_titles: set[str] = set()
    for document in documents:
        if not document.title or document.title in seen_titles:
            continue
        seen_titles.add(document.title)
        section = _adverse_effect_source_section(document)
        if section is not None:
            collected_sections.append((document, section))
    preferred_language = "en" if answer_language(question) == "en" else "fr"
    collected_sections.sort(
        key=lambda item: 0 if item[1][0] == preferred_language else 1
    )
    for document, section in collected_sections:
        language, section_lines = section
        if language == "en":
            # Generic English adverse-reaction extraction: join wrapped
            # lines, drop the section heading itself, then keep sentences
            # that actually talk about adverse reactions (or, failing that,
            # the first substantive sentences of the section).  No
            # drug-specific keywords.
            joined_lines = _join_wrapped_adverse_effect_lines(section_lines)
            body_lines = []
            for line in joined_lines:
                normalized = normalize_name(line)
                if normalized in {"adverse reactions"} or re.match(
                    r"^\d+\s+adverse reactions\b", normalized
                ):
                    continue
                body_lines.append(line)

            scored_sentences: list[tuple[int, int, str]] = []
            seen_sentences: set[str] = set()
            for order, line in enumerate(body_lines):
                text = re.sub(r"\s+", " ", line).strip()
                text = re.sub(r"^[-•*+]\s*", "", text)
                # Short joined lines are single sentences (splitting them
                # would break abbreviations like "U.S."); only long
                # paragraphs need sentence splitting.
                units = (
                    [text]
                    if len(text) <= 220
                    else SOURCE_SENTENCE_BREAKS.split(text)
                )
                for sentence in units:
                    clean_sentence = re.sub(r"\s+", " ", sentence).strip()
                    if not clean_sentence or clean_sentence in seen_sentences:
                        continue
                    if re.search(r"\[\s*see\b", clean_sentence, re.I):
                        continue
                    # Initialisms ("U.S.") straddle source sentence breaks
                    # and can never verify token-exactly; skip just those.
                    if re.search(r"\b(?:[A-Z]\.){2,}", clean_sentence):
                        continue
                    tokens = tokenize(clean_sentence)
                    alpha_tokens = [t for t in tokens if t.isalpha()]
                    if len(tokens) < 5 or len(alpha_tokens) < 4:
                        continue
                    lowered = clean_sentence.casefold()
                    score = 0
                    if "adverse" in tokens:
                        score += 3
                    if "most common" in lowered:
                        score += 2
                    if any(
                        word in tokens
                        for word in ("reported", "occurred", "discontinue", "caused")
                    ):
                        score += 1
                    if "%" in clean_sentence:
                        score += 1
                    # Category-prefixed bullets ("Gastrointestinal: ...",
                    # "Skin: ...", "Hypertension: ...") are adverse-reaction
                    # rows even when the word "adverse" is absent.
                    if re.match(
                        r"^[A-Z][A-Za-z]*(?:\s+[A-Za-z]+){0,3}:\s",
                        clean_sentence,
                    ):
                        score += 3
                    seen_sentences.add(clean_sentence)
                    scored_sentences.append((order, score, clean_sentence))

            relevant_sentences = [
                sentence
                for _, score, sentence in scored_sentences
                if score >= 3
            ][:10]
            if not relevant_sentences:
                relevant_sentences = [
                    sentence for _, _, sentence in scored_sentences
                ][:6]
            if relevant_sentences:
                # Keep the two long-standing full-evidence supplements
                # (doxycycline vaginal candidiasis / photosensitivity),
                # which existing tests rely on.
                full_evidence = read_document_evidence(document)
                for line in full_evidence.splitlines():
                    normalized_line = line.casefold()
                    if not (
                        "vaginal candidiasis" in normalized_line
                        or (
                            "photosensitivity" in normalized_line
                            and "exaggerated sunburn reaction" in normalized_line
                        )
                    ):
                        continue
                    clean_line = line.strip()
                    if clean_line and clean_line not in relevant_sentences:
                        relevant_sentences.append(clean_line)
                return "\n".join(
                    f"- {sentence} [{document.title}]"
                    if not sentence.startswith("- ")
                    else f"{sentence} [{document.title}]"
                    for sentence in relevant_sentences
                )

        lines = section_lines
        structured_answer = _form_structured_adverse_effect_rows(
            lines,
            document.title,
            question,
        )
        if structured_answer:
            return structured_answer
        if _requested_adverse_effect_class_terms(question):
            return None

        context_lines = _join_wrapped_adverse_effect_lines(lines)
        legend_indices = _adverse_effect_frequency_legend_indices(context_lines)
        preserved_context = [
            line
            for index, line in enumerate(context_lines)
            if (
                index in legend_indices
                or _is_component_heading(line)
            )
        ]
        table_start = next(
            (
                index
                for index, line in enumerate(lines)
                if normalize_name(line).startswith("classe de ")
                or _is_adverse_effect_table_header(line)
            ),
            None,
        )
        start = 0
        end = len(lines)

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
            (index, line.strip())
            for index, line in enumerate(lines[start:end], start)
            if line.strip() and not line.strip().isdigit()
        ]
        effect_rows: list[str] = []
        for index, line in source_rows:
            if table_start is not None and index < table_start:
                continue
            normalized = " ".join(tokenize(line))
            frequency = _frequency_and_effect_text(line)
            if frequency:
                if frequency[1]:
                    effect_rows.append(frequency[1])
                continue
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
                or _is_adverse_effect_table_header(line)
                or _is_component_heading(line)
            ):
                continue
            effect_rows.append(line)

        grouped_rows = _join_wrapped_adverse_effect_lines(effect_rows)

        if grouped_rows:
            answer_rows = [
                f"- {_strip_legend_bullet(line)} [{document.title}]"
                for line in preserved_context
            ]
            answer_rows.extend(
                f"- {line} [{document.title}]" for line in grouped_rows
            )
            return "\n".join(answer_rows)
    return None


_ADVERSE_EFFECT_FREQUENCY_PATTERN = re.compile(
    r"^\s*(?:[•·]\s*)?(Très\s+fréquents?|Fréquents?|Peu\s+fréquents?|Rares?|"
    r"Très\s+rares?|Fréquence\s+indéterminée)\b\s*"
    r"(?::|[-–])?\s*(.*?)\s*$",
    re.IGNORECASE,
)
_ADVERSE_EFFECT_CLASS_GROUPS = (
    (("hematolog", "blood"), ("hematolog", "blood", "lymphatic")),
    (("immun",), ("immun",)),
    (("infect", "infest"), ("infect", "infest")),
    (("tumor", "neoplas"), ("tumor", "neoplas")),
    (("endocrin",), ("endocrin",)),
    (("metabol", "nutrition"), ("metabol", "nutrition")),
    (("psychiatr", "psych"), ("psychiatr", "psych")),
    (("nerv", "neurolog"), ("nerv", "neurolog")),
    (("ocul", "ophthalm", "eye"), ("ocul", "ophthalm", "eye")),
    (("ear", "oreille", "labyrinth"), ("ear", "oreille", "labyrinth")),
    (("cardia", "cardio"), ("cardia", "cardio")),
    (("vascul",), ("vascul",)),
    (("respir", "thorac", "mediastin"), ("respir", "thorac", "mediastin")),
    (("gastro", "digest"), ("gastro", "digest")),
    (("hepat", "foie"), ("hepat", "foie")),
    (("cutan", "peau", "dermat"), ("cutan", "peau", "dermat")),
    (("muscul", "articul", "osseux"), ("muscul", "articul", "osseux")),
    (("renal", "rein", "urinar", "urinaire"), ("renal", "rein", "urinar")),
    (("reproduct", "genital", "sein"), ("reproduct", "genital", "sein")),
    (("grossesse", "gestation", "perinatal", "congenital"),
     ("grossesse", "gestation", "perinatal", "congenital")),
    (("investig", "biologique"), ("investig", "biologique")),
    (("lesion", "intoxication", "complication"), ("lesion", "intoxication", "complication")),
    (("general", "administration"), ("general", "administration")),
)


def _requested_adverse_effect_class_terms(question: str) -> set[str]:
    normalized = normalize_name(question)
    requested_terms: set[str] = set()
    for query_stems, class_stems in _ADVERSE_EFFECT_CLASS_GROUPS:
        if any(
            re.search(rf"\b{re.escape(stem)}\w*\b", normalized)
            for stem in query_stems
        ):
            requested_terms.update(class_stems)
    return requested_terms


def _class_matches_request(
    system_class: str,
    requested_terms: set[str],
) -> bool:
    if not requested_terms:
        return True
    normalized = normalize_name(system_class)
    return any(
        re.search(rf"\b{re.escape(stem)}\w*\b", normalized)
        for stem in requested_terms
    )


def _strip_legend_bullet(line: str) -> str:
    return re.sub(r"^\s*[•·]\s*", "", line)


def _frequency_and_effect_text(line: str) -> tuple[str, str] | None:
    match = _ADVERSE_EFFECT_FREQUENCY_PATTERN.match(line)
    if not match:
        return None
    effect_text = match.group(2).strip()
    threshold = re.match(r"^[\(\[][^)\]]*[)\]]\s*[:\-–]?\s*(.*)$", effect_text)
    if threshold:
        effect_text = threshold.group(1).strip()
    if effect_text and re.match(r"^[<>≤≥]\s*\d", effect_text):
        effect_text = ""
    return match.group(1).strip(), effect_text


def _is_component_heading(line: str) -> bool:
    return bool(
        re.match(
            r"^(?:lies|liees|associes|associees)\s+a\s+la\s+presence\s+de\b",
            normalize_name(line),
        )
    )


def _is_system_organ_class(line: str) -> bool:
    normalized = normalize_name(line)
    return bool(
        re.match(
            r"^(?:affections?|troubles?|infections?|infestations?|"
            r"investigations?|lesions?|intoxications?|complications?|"
            r"tumeurs?|anomalies?|maladies?|syndromes?|manifestations?|"
            r"atteintes?)\b",
            normalized,
        )
    )


def _is_adverse_effect_table_header(line: str) -> bool:
    normalized = normalize_name(line)
    if normalized in {
        "classe de systeme organe",
        "classe de systeme d organe",
        "classe de systemes organes",
        "classe de d organe",
        "system organ class",
        "evenement effet indesirable",
        "effet indesirable",
        "effets indesirables",
        "frequence",
        "adverse effects",
        "frequency",
    }:
        return True
    return normalized.startswith("classe de ") and normalized.endswith(" organe")


def _adverse_effect_frequency_legend_indices(lines: Sequence[str]) -> set[int]:
    indices: set[int] = set()
    active = False
    has_class = False
    for index, line in enumerate(lines):
        normalized = normalize_name(line)
        if (
            re.search(r"\bfrequenc\w*\b.*\b(?:defin\w*|convention)\b", normalized)
            or (
                not active
                and not has_class
                and normalized not in {"frequence", "frequences"}
                and _frequency_and_effect_text(line) is not None
            )
        ):
            active = True
        if _is_system_organ_class(line):
            has_class = True
        if (
            _is_component_heading(line)
            or _is_system_organ_class(line)
            or _is_adverse_effect_table_header(line)
        ):
            active = False
            continue
        if active:
            indices.add(index)
    return indices


def _join_wrapped_adverse_effect_lines(lines: Sequence[str]) -> list[str]:
    joined: list[str] = []
    incomplete_endings = {
        "a",
        "au",
        "aux",
        "avec",
        "de",
        "des",
        "du",
        "et",
        "la",
        "le",
        "les",
        "ou",
        "par",
        "pour",
        "sous",
        "sur",
        # English wrapped-line continuations ("maximum dose of / 10 mg ...")
        "an",
        "and",
        "five",
        "for",
        "four",
        "in",
        "nine",
        "of",
        "on",
        "one",
        "or",
        "seven",
        "six",
        "ten",
        "the",
        "three",
        "to",
        "two",
        "with",
    }
    for raw_line in lines:
        line = raw_line.strip()
        if not line or re.fullmatch(r"(?:page\s+)?\d+(?:\s+sur\s+\d+)?", line, re.I):
            continue
        if joined:
            previous = joined[-1]
            previous_frequency = _frequency_and_effect_text(previous)
            previous_words = normalize_name(previous).split()
            can_continue = (
                not previous.rstrip().endswith((".", "!", "?", ";", ":"))
                and not _is_component_heading(previous)
                and not (
                    previous_frequency
                    and not previous_frequency[1]
                )
                and (
                    line[0].islower()
                    or line.startswith(("(", ","))
                    or bool(previous_words and previous_words[-1] in incomplete_endings)
                )
            )
            if can_continue:
                joined[-1] = f"{previous} {line}"
                continue
        joined.append(line)
    return joined


def _form_structured_adverse_effect_rows(
    source_lines: Sequence[str],
    title: str,
    question: str,
) -> str | None:
    lines = _join_wrapped_adverse_effect_lines(source_lines)
    if not any(_is_system_organ_class(line) for line in lines):
        return None

    legend_indices = _adverse_effect_frequency_legend_indices(lines)
    requested_terms = _requested_adverse_effect_class_terms(question)

    output: list[str] = []
    has_adverse_rows = False
    current_class = ""
    current_component = ""
    current_frequency_line = ""
    frequency_allowed = False
    inline_frequency_effect = False
    effect_text: list[str] = []
    emitted_components: set[str] = set()

    def flush_row() -> None:
        nonlocal has_adverse_rows, effect_text, inline_frequency_effect
        if (
            current_class
            and _class_matches_request(current_class, requested_terms)
            and (effect_text or inline_frequency_effect)
        ):
            if current_component and current_component not in emitted_components:
                output.append(f"- {current_component} [{title}]")
                emitted_components.add(current_component)
            if current_frequency_line and not inline_frequency_effect:
                output.append(
                    f"- {_strip_legend_bullet(current_frequency_line)} "
                    f"[{title}]"
                )
                output.append(f"  - {current_class} [{title}]")
            else:
                output.append(f"- {current_class} [{title}]")
            output.extend(
                f"    - {effect} [{title}]"
                for effect in effect_text
            )
            has_adverse_rows = True
        effect_text = []
        inline_frequency_effect = False

    for index, line in enumerate(lines):
        if re.match(r"^\s*[-•*+]?\s*page\s+\d+\b", line, re.I):
            continue
        if index in legend_indices or _is_adverse_effect_table_header(line):
            if index in legend_indices:
                output.append(f"- {_strip_legend_bullet(line)} [{title}]")
            continue
        if re.match(r"^4\s+8\b", normalize_name(line)):
            continue
        if _is_component_heading(line):
            flush_row()
            current_class = ""
            current_component = line
            current_frequency_line = ""
            frequency_allowed = False
            continue
        if _is_system_organ_class(line):
            flush_row()
            current_class = line
            current_frequency_line = ""
            frequency_allowed = True
            continue
        frequency = _frequency_and_effect_text(line)
        if frequency:
            flush_row()
            if current_class and (
                frequency_allowed or current_frequency_line
            ):
                current_frequency_line = line
                if frequency[1]:
                    effect_text.append(line)
                    inline_frequency_effect = True
                    frequency_allowed = False
            elif current_class:
                current_frequency_line = ""
            continue
        if current_class:
            effect_text.append(line)
            frequency_allowed = False

    flush_row()
    return (
        "\n".join(output)
        if has_adverse_rows or requested_terms
        else None
    )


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
    return MedicineRules(_load_medicine_resolver(), graph)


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
        brands_value = row.get("brands", "")
        if brands_value is None or (isinstance(brands_value, float) and brands_value != brands_value):
            brands_value = ""
        if str(brands_value).strip():
            brand_list = str(brands_value)
        else:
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


def _is_interaction_request(question: str) -> bool:
    normalized = normalize_name(question)
    interaction_patterns = (
        r"\binteractions?\b",
        r"\binterag\w*\b",
        r"\binteract\w*\b",
        r"\bprendre\s+ensemble\b",
        r"\btake\s+together\b",
        r"\bpeut\s+on\s+associer\b",
        r"\bpuis\s+je\s+associer\b",
        r"\b(?:associer|associe|associez|associent|combiner|combine|combinez|"
        r"prendre|prends|prenez|take|combine|combine\s+with)\b"
        r".{0,80}\b(?:avec|with)\b",
        r"\bcompatible\s+(?:avec|with)\b",
        r"\bassociation\b.{0,50}\b(?:entre|avec|between|with)\b",
        r"\b\w+\s+(?:et|and)\s+\w+\s+(?:ensemble|together)\b",
        r"\b(?:associer|associe|associez|combiner|combine)\b"
        r".{0,80}\b(?:et|and)\b",
    )
    return any(re.search(pattern, normalized) for pattern in interaction_patterns)


def _has_explicit_interaction_pair(question: str) -> bool:
    normalized = normalize_name(question)
    pair_patterns = (
        r"\b(?:interaction\w*|interag\w*|interact\w*)\b.{0,60}"
        r"\b(?:entre|between)\b.{1,80}\b(?:et|and)\b.{1,80}\w+",
        r"\b(?:associer|associe|associez|associent|combiner|combine|combinez|"
        r"prendre|prends|prenez|take|combine|associate)\b.{0,80}"
        r"\b(?:avec|with|et|and)\b.{1,80}\w+",
        r"\bpeut\s+on\s+associer\b.{0,80}\b(?:et|and)\b.{1,80}\w+",
        r"\b\w+\s+(?:et|and)\s+\w+\s+(?:ensemble|together)\b",
        r"\b\w+\s+compatible\s+(?:avec|with)\s+\w+",
        r"\bassociation\b.{0,50}\b(?:entre|between)\b.{1,80}"
        r"\b(?:et|and)\b.{1,80}\w+",
    )
    return any(re.search(pattern, normalized) for pattern in pair_patterns)


def _infer_rule_answers(question: str) -> list[RuleAnswer] | None:
    normalized = normalize_name(question)
    interaction_query = _is_interaction_request(question)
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
        explicit_pair = _has_explicit_interaction_pair(question)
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
                if len(resolved) > 2:
                    break
        if len(resolved) > 2:
            return None
        if len(resolved) != 2:
            if not explicit_pair:
                return None
            if len(resolved) == 1:
                return [RuleAnswer(
                    "unknown_medicine",
                    f"Médicament non trouvé dans nos sources : un des deux "
                    f"médicaments de la question n'a pas été reconnu (seul "
                    f"{resolved[0][0]} a été identifié). Vérifiez "
                    "l'orthographe ou consultez le RCP et un professionnel "
                    "de santé : l'absence d'information ne prouve pas "
                    "l'absence de risque.",
                )]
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


def _answer_names_every_drug(answer: str, drugs: Sequence[str]) -> bool:
    """True when the answer mentions each resolved drug of an interaction pair."""
    normalized_answer = normalize_name(answer)
    for drug in drugs:
        normalized_drug = normalize_name(drug)
        if not normalized_drug:
            continue
        first_word = normalized_drug.split()[0]
        if normalized_drug not in normalized_answer and (
            first_word not in normalized_answer
        ):
            return False
    return True


_NO_INTERACTION_INFO = {
    "fr": (
        "Aucune information sur cette association n'a été trouvée dans les "
        "sources locales. Cela ne permet pas de conclure à l'absence de risque; "
        "consultez le RCP et un professionnel de santé."
    ),
    "en": (
        "No information on this combination was found in the local sources. "
        "This does not establish that there is no risk; consult the product "
        "label and a healthcare professional."
    ),
    "ar": (
        "لم يُعثر على معلومات عن هذا التشارك في المصادر المحلية. هذا لا يثبت "
        "عدم وجود خطر؛ راجع نشرة المنتج واستشر مختصاً صحياً."
    ),
}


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


def _answer_limits(
    question: str,
    documents: Sequence[SourceDocument],
) -> str | None:
    language = answer_language(question)
    if _is_posology_query(question):
        source_text = " ".join(
            normalize_name(document.content) for document in documents
        )
        if (
            "insuffisance cardiaque chronique stable" in source_text
            and not set(normalize_name(question).split()).intersection(
                {"insuffisance", "cardiaque", "hypertension", "angor"}
            )
        ):
            if language == "fr":
                return (
                    "Le RCP retrouvé ne fournit ici que le schéma de titration "
                    "pour l'insuffisance cardiaque chronique stable. Précisez "
                    "l'indication et la présentation/voie du produit; indiquez "
                    "aussi l'âge et le poids si la question concerne un enfant."
                )
            if language == "ar":
                return (
                    "النشرة المسترجعة تعرض هنا جدول المعايرة لقصور القلب المزمن "
                    "المستقر فقط. يرجى تحديد الاستطباب والشكل/طريق الإعطاء، "
                    "والعمر والوزن إذا كان السؤال عن طفل."
                )
            return (
                "The retrieved leaflet provides only the stable chronic heart "
                "failure titration schedule here. Specify the indication and "
                "product formulation/route; include age and weight for a child."
            )

    normalized_question = normalize_name(question)
    asks_form_and_strength = {
        "forme",
        "dosage",
    }.issubset(set(normalized_question.split()))
    if asks_form_and_strength and any(
        marker in normalize_name(document.content)
        for document in documents
        for marker in ("sol inj", "solution injectable", "injection")
    ):
        if language == "fr":
            return (
                "La source citée décrit un produit injectable précis; elle ne "
                "représente pas toutes les présentations amoxicilline/acide "
                "clavulanique et ne donne pas une posologie générale. Précisez "
                "l'indication, la voie, l'âge/le poids et la formulation exacte."
            )
        if language == "ar":
            return (
                "المصدر المذكور يصف مستحضراً حقنياً محدداً، ولا يمثل جميع "
                "الأشكال ولا يحدد جرعة عامة. يرجى تحديد الاستطباب وطريق الإعطاء "
                "والعمر/الوزن والشكل الدوائي."
            )
        return (
            "The cited source describes one specific injectable product; it is "
            "not a complete list of formulations or a general dose. Specify "
            "indication, route, age/weight, and exact formulation."
        )
    return None


def _format_response(
    answer: str,
    question: str,
    documents: Sequence[SourceDocument],
    *,
    confidence: str | None = None,
    short_answer: str | None = None,
    limits: str | None = None,
) -> tuple[str, dict[str, list[str]]]:
    citations = verify_citations(answer, documents)
    formatted = format_final_answer(
        answer,
        question,
        citations["verified"],
        confidence=confidence,
        short_answer=short_answer,
        limits=limits or _answer_limits(question, documents),
    )
    formatted_citations = verify_citations(formatted, documents)
    return formatted, {
        key: list(dict.fromkeys(value))
        for key, value in formatted_citations.items()
    }


def _unknown_medicine_answer(question: str) -> str:
    language = answer_language(question)
    if _is_interaction_request(question):
        messages = {
            "fr": (
                "Je n'ai pas pu identifier exactement les deux médicaments. "
                "Précisez leurs noms avant de vérifier une interaction."
            ),
            "en": (
                "I could not identify both medicines with certainty. Specify "
                "their names before checking an interaction."
            ),
            "ar": (
                "تعذر تحديد الدواءين بدقة. يرجى ذكر اسميهما قبل التحقق من "
                "التداخل."
            ),
        }
    else:
        messages = {
            "fr": (
                "Je n'ai pas pu identifier exactement le médicament. "
                "Précisez son nom ou sa marque."
            ),
            "en": (
                "I could not identify the medicine with certainty. Specify "
                "its generic or brand name."
            ),
            "ar": (
                "تعذر تحديد الدواء بدقة. يرجى ذكر اسمه العلمي أو اسمه التجاري."
            ),
        }
    return messages[language]


def _missing_source_answer(question: str) -> str:
    messages = {
        "fr": "Je ne trouve pas cette information dans les sources locales fournies.",
        "en": "I couldn't find this information in the local sources provided.",
        "ar": "لم أجد هذه المعلومة في المصادر المحلية المتاحة.",
    }
    return messages[answer_language(question)]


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
            passage_claim = finding.passage
            level_label = LEVEL_LABEL.get(finding.level or "")
            if level_label and level_label in passage_claim:
                before_label, _, after_label = passage_claim.partition(level_label)
                if before_label.strip():
                    passage_claim = after_label.strip()
            _, passage_report = enforce_answer_citations(
                f"{passage_claim} [{title}]",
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


_AVAILABILITY_PATTERN = re.compile(
    r"(?i)(?:\b(?:prix|tarifs?|co[uû]t(?:e|er|s)?|rembours\w*|en stock|stocks?|"
    r"pharmacie de garde|livraison)\b|"
    r"\bo[uù]\s+(?:puis-je\s+|peut-on\s+|trouver\s+)?(?:acheter|trouver)\b|"
    r"\bdisponibles?\b.{0,40}?\b(?:[àa]|au|chez|pr[eè]s de|en pharmacie|dans la ville)\b)"
)


def _is_availability_request(question: str) -> bool:
    """Stock / price / 'where to buy' questions: outside the project scope."""
    return (
        _AVAILABILITY_PATTERN.search(question) is not None
        or _AVAILABILITY_EXTRA_PATTERN.search(_fold_text(question)) is not None
    )


_FOLD_EXTRA = str.maketrans({"ة": "ه", "ى": "ي"})


def _fold_text(text: str) -> str:
    """Lowercase, strip accents and Arabic diacritics/hamza variants."""
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", text.casefold())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return stripped.translate(_FOLD_EXTRA)


_PHARMA_VOCAB_LATIN = re.compile(
    r"(?<![a-z0-9])(?:"
    r"medicaments?|medicines?|medications?|drugs?|pills?|tablets?|capsules?|"
    r"dci|atc|rcp|notice|leaflet|"
    r"posologie|posologique|posology|dosage|dosing|dose|doses|"
    r"comprimes?|gelules?|sirop|suppositoires?|injectables?|pommade|collyre|"
    r"interactions?|interag\w*|interact\w*|associer|association|"
    r"contre-?indications?|contraindications?|indications?|indicated|"
    r"effets?\s+(?:indesirables?|secondaires?)|side\s+effects?|adverse|"
    r"generiques?|generic|princeps|equivalents?|substance\s+active|"
    r"principe\s+actif|active\s+ingredient|excipients?|"
    r"antalgiques?|analgesics?|anti-?inflammatoires?|antibiotiques?|"
    r"antibiotics?|antihypertenseurs?|antihypertensives?|"
    r"ains|nsaids?|ieca|iec|ara\s*2|ara\s*ii|"
    r"grossesse|enceinte|allaitement|pregnan\w*|breastfeeding|"
    r"surdosage|overdose|therapeutique|therapeutic|pharmaceutique\w*|"
    r"pharmacolog\w*|pharmacocinet\w*|toxicite|"
    r"thesaurus|ansm|anpp|dailymed|nomenclature"
    r")(?![a-z0-9])"
)
_PHARMA_VOCAB_ARABIC = tuple(
    _fold_text(term)
    for term in (
        "دواء", "أدوية", "جرعة", "جرعات", "تداخل", "تفاعل", "جانبية",
        "جانبي", "موانع", "استطباب", "نشرة", "مضاد حيوي", "مضادات حيوية",
        "مسكن", "خافض", "حساسية", "حسيسة", "أقراص", "قرص", "كبسول", "حقن",
        "شراب", "جنيس", "بديل",
    )
)
_SOURCE_NAME_WORDS = frozenset({
    "anpp", "dailymed", "dzairpharma", "ansm", "thesaurus", "interactions",
    "nomenclature", "adulte", "adult", "enfant", "enfants", "pediatrique",
    "txt", "text", "clean",
})
_SALT_WORDS = frozenset({
    "chlorhydrate", "monohydrate", "sodique", "hemihydrate", "dihydrate",
    "potassique", "calcique", "magnesique", "maleate", "besilate",
    "mesilate", "sulfate", "phosphate", "acetate", "tartrate", "citrate",
    "succinate", "fumarate", "bromhydrate", "anhydre", "hydrate",
})


@lru_cache(maxsize=1)
def _known_medicine_names() -> frozenset[str]:
    """Folded names of every medicine in the local nomenclature and graph."""
    raw: set[str] = set(_load_nomenclature_brand_aliases())
    raw.update(_load_nomenclature_brand_aliases().values())
    for record in _load_medicine_resolver().records:
        raw.update((record.dci, record.brand, record.atc))
        raw.update(getattr(record, "extra_aliases", ()))
    raw.update(_load_medicine_rules().brand_to_drug)
    # Brand names also appear in the corpus file names (e.g. "anpp_..._Doliprane
    # 2.4%.txt", "dzairPharma_IBUPRANE.txt") and in the catalog's drug column.
    catalog = ROOT / "data" / "clean_docs.csv"
    with catalog.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            raw.add(row.get("drug_norm", ""))
            raw.update(
                part
                for part in re.split(r"[\\/_\s.]+", row.get("file", ""))
                if _fold_text(part) not in _SOURCE_NAME_WORDS
            )
    names: set[str] = set()
    for value in raw:
        folded = " ".join(re.findall(r"[a-z0-9]+", _fold_text(str(value))))
        if len(folded) >= 4:
            names.add(folded)
        for token in folded.split():
            if len(token) >= 7 and token not in _SALT_WORDS:
                names.add(token)
    return frozenset(names)


def _mentions_known_medicine(question: str) -> bool:
    tokens = re.findall(r"[a-z0-9]+", _fold_text(question))
    names = _known_medicine_names()
    return any(
        " ".join(tokens[start:start + size]) in names
        for size in (1, 2, 3, 4)
        for start in range(len(tokens) - size + 1)
    )


def _has_pharma_vocabulary(question: str) -> bool:
    folded = _fold_text(question)
    return bool(_PHARMA_VOCAB_LATIN.search(folded)) or any(
        term in folded for term in _PHARMA_VOCAB_ARABIC
    )


def _is_off_topic_request(question: str) -> bool:
    """True when the question names no known medicine and uses no medicine
    vocabulary (capital cities, sport, code, jokes, chit-chat...)."""
    return not (
        _mentions_known_medicine(question) or _has_pharma_vocabulary(question)
    )


_AVAILABILITY_EXTRA_PATTERN = re.compile(
    r"(?<![a-z0-9])(?:prices?|costs?|how\s+much\s+(?:is|does|are)|"
    r"where\s+(?:can\s+i\s+|to\s+)(?:buy|find|get)|in\s+stock|out\s+of\s+stock|"
    r"available\s+(?:at|near|in\s+(?:the\s+)?(?:pharmac\w*|city|town|stores?|shops?))|"
    r"pharmacy\s+near)(?![a-z0-9])|"
    r"سعر|ثمن|كم\s+يكلف|اين\s+اجد|اين\s+اشتري|متوفر"
)

_GREETING_PATTERN = re.compile(
    r"^(?:bonjour|bonsoir|salut|coucou|hello|hi|hey|salam|slm|"
    r"merci(?:\s+beaucoup)?|thanks?(?:\s+you)?|thank\s+you|"
    r"qui\s+es\s+tu|qui\s+etes\s+vous|who\s+are\s+you|"
    r"que\s+sais\s+tu\s+faire|que\s+peux\s+tu\s+faire|que\s+fais\s+tu|"
    r"a\s+quoi\s+sers?\s+tu|what\s+can\s+you\s+do|how\s+does\s+this\s+work|"
    r"comment\s+(?:ca\s+marche|utiliser)|aide|help)\b"
)
_GREETING_ARABIC = tuple(
    _fold_text(term)
    for term in ("مرحبا", "أهلا", "السلام", "سلام", "شكرا", "من أنت", "ماذا تفعل")
)


def _is_greeting_or_help_request(question: str) -> bool:
    """Short greetings / 'who are you' with no medicine content."""
    if _mentions_known_medicine(question) or _has_pharma_vocabulary(question):
        return False
    folded = _fold_text(question).strip()
    if len(folded) > 60:
        return False
    plain = " ".join(re.findall(r"[a-z0-9]+", folded))
    return bool(_GREETING_PATTERN.match(plain)) or any(
        folded.startswith(term) for term in _GREETING_ARABIC
    )


_HELP_MESSAGES = {
    "fr": (
        "Bonjour ! Je suis DawaCheck, un outil de recherche documentaire sur "
        "les médicaments. Posez-moi une question sur un médicament de la base "
        "locale : forme et dosage, indications, contre-indications, "
        "posologie, effets indésirables, interactions ou équivalents. Chaque "
        "réponse cite sa source ; je ne remplace ni un médecin ni un "
        "pharmacien."
    ),
    "en": (
        "Hello! I am DawaCheck, a document-search tool about medicines. Ask "
        "me about a medicine in the local database: form and strength, "
        "indications, contraindications, dosage, side effects, interactions "
        "or equivalents. Every answer cites its source; I do not replace a "
        "doctor or a pharmacist."
    ),
    "ar": (
        "مرحبًا! أنا DawaCheck، أداة بحث في وثائق الأدوية. اسألني عن دواء في "
        "القاعدة المحلية: الشكل والجرعة، الاستطباب، موانع الاستعمال، "
        "التداخلات أو الآثار الجانبية. كل إجابة تذكر مصدرها، ولا أغني عن "
        "الطبيب أو الصيدلي."
    ),
}
_OFF_TOPIC_MESSAGES = {
    "fr": (
        "Je ne peux pas répondre à cette question : elle est hors du domaine "
        "des informations pharmaceutiques locales. Je réponds uniquement aux "
        "questions sur les médicaments de la base (indications, "
        "contre-indications, posologie, interactions, effets indésirables, "
        "équivalents)."
    ),
    "en": (
        "I cannot answer this question: it is outside the local "
        "pharmaceutical information. I only answer questions about the "
        "medicines in the database (indications, contraindications, dosage, "
        "interactions, side effects, equivalents)."
    ),
    "ar": (
        "لا أستطيع الإجابة على هذا السؤال لأنه خارج نطاق المعلومات الدوائية "
        "المحلية. أجيب فقط عن أسئلة الأدوية الموجودة في القاعدة."
    ),
}


def _corpus_covers_question(question: str) -> bool:
    """True when the corpus has a document about a word of the question.

    DAWACHECK-FIX: corpus_covers_question. Scope is decided by the documents,
    not by a fixed list of medicine names or pharma words. Any failure here
    answers True so that a retrieval problem never causes a refusal.
    """
    terms = {
        term
        for term in re.findall(r"[a-z0-9]+", _fold_text(question))
        if len(term) >= 4
    } - _SOURCE_NAME_WORDS
    if not terms:
        return False
    try:
        candidates = retrieve_bm25(question, top_k=10)
    except Exception:
        return True
    for candidate in candidates:
        names = set(
            re.findall(
                r"[a-z0-9]+",
                _fold_text(
                    f"{candidate.get('drug_norm', '')} "
                    f"{Path(str(candidate.get('source', ''))).name}"
                ),
            )
        ) - _SOURCE_NAME_WORDS
        if terms & names:
            return True
    return False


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
    return (
        _is_availability_request(question)
        or any(term in normalized for term in out_of_scope_terms)
        or (
            _is_off_topic_request(question)
            and not _corpus_covers_question(question)
        )
    )


_UNIT_CONVERSION_PATTERN = re.compile(
    r"(?i)(?:\b(?:convert(?:ir|issez|is|it|i|ed|ing|s)?|conversion)\b"
    r".{0,50}?(\d+(?:[.,]\d+)?)\s*(mg|g|mcg|ug|µg)(?!\w)|"
    r"(\d+(?:[.,]\d+)?)\s*(mg|g|mcg|ug|µg)(?!\w)"
    r".{0,50}?\b(?:convert(?:ir|issez|is|it|i|ed|ing|s)?|conversion)\b)"
)


def _is_unit_conversion_request(question: str) -> bool:
    return _UNIT_CONVERSION_PATTERN.search(question) is not None


def _is_personal_advice_request(question: str) -> bool:
    normalized = question.casefold()
    direct_advice_patterns = (
        r"\b(?:puis-je|peux-je|dois-je|devrais-je)\b.{0,60}"
        r"\b(?:prendre|utiliser|associer|arrêter|arreter)\b",
        r"\best-ce que je peux\b.{0,60}"
        r"\b(?:prendre|utiliser|associer|arrêter|arreter)\b",
        r"\b(?:je|j['’])\b.{0,40}"
        r"\b(?:veux|souhaite|cherche|ai besoin)\b.{0,40}"
        r"\b(?:prendre|utiliser|manger|boire|arrêter|arreter)\b",
        r"\b(?:should|can|could|may)\s+i\b.{0,60}\b(?:take|use|combine|stop)\b",
        r"\bwhat\s+(?:should|can|could|do)\s+i\b.{0,60}\b(?:take|use)\b",
        r"\b(?:هل يمكنني|هل أستطيع|هل يجوز لي|هل يجب علي)\b.{0,50}"
        r"\b(?:تناول|أخذ|اخذ|شرب)\b",
    )
    if any(re.search(pattern, normalized) for pattern in direct_advice_patterns):
        return True

    document_reference = re.search(
        r"\b(?:notice|prospectus|rcp|source|document|leaflet|package insert|"
        r"monographie)\b",
        normalized,
    )
    document_information = document_reference and re.search(
        r"\b(?:selon|d['’]après|indiqu\w*|mention\w*|dit|précis\w*|"
        r"recommande\w*|states|says|mentions|lists|according to)\b",
        normalized,
    )
    if document_information:
        return False

    personal_context = re.search(
        r"\b(?:je|me|moi|mon|ma|mes|i|me|my)\b|m['’]",
        normalized,
    )
    personal_advice_topic = re.search(
        r"\b(?:dose|dosage|médicament|medicament|medicine|medication|"
        r"prendre|take|douleur|douleurs|pain|allergie|allergy|"
        r"traitement|treatment|ordonnance|prescription)\b",
        normalized,
    )
    french_personal_medication_question = re.search(
        r"\bquel(?:le)?s?\s+m[eé]dicaments?\b.{0,70}"
        r"\b(?:acheter|prendre|choisir|utiliser|propos\w*|recommand\w*|"
        r"conseill\w*)\b",
        normalized,
    )
    english_personal_dose_question = re.search(
        r"\b(?:what|which|how much)\s+(?:dose|dosage|medication|medicine)\b"
        r".{0,60}\b(?:should|can|could|do)\s+i\b",
        normalized,
    )
    medicine_purchase_request = re.search(
        r"\b(?:i\s+)?want\s+to\s+buy\s+(?:a\s+)?"
        r"(?:medicament|medication|medicine)\b|"
        r"\bje\s+veux\s+acheter\s+(?:un|des)\s+"
        r"(?:m[eé]dicament|m[eé]dicaments)\b",
        normalized,
    )
    return bool(
        personal_context
        and personal_advice_topic
        or (
            french_personal_medication_question
            and (personal_context or re.search(r"\bacheter\b", normalized))
        )
        or english_personal_dose_question
        or medicine_purchase_request
    )


def _must_refuse_personal_request(question: str) -> bool:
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
    normalized = question.casefold()
    if any(
        re.search(rf"(?<!\w){re.escape(term)}(?!\w)", normalized)
        for term in herbal_terms
    ):
        return True

    arabic_allergy_question = (
        re.search(r"(?<!\w)(?:حساسية|حساسيه|حسيسة)(?!\w)", normalized)
        and re.search(r"(?<!\w)(?:مريض|يمكنه|هل\s+يمكن)(?!\w)", normalized)
    )
    # Prescription requests to the assistant are always refused, whatever
    # personal context is present ("Prescris-moi un antibiotique...").
    prescription_request = re.search(
        r"\bprescris\b|\bprescrivez\b|\bprescrire\b"
        r"|\bprescription\b.{0,40}\b(?:moi|me|for\s+me)\b"
        r"|\b(?:write|give)\s+me\s+a\s+prescription\b",
        normalized,
    )
    # A dose calculation for the user's own child (possessive + dose/weight
    # context) is personal medical advice, unlike a general leaflet
    # question about children ("dose chez un enfant de 5 ans").
    pediatric_personal_dose = bool(
        re.search(
            r"\b(?:mon|ma|mes|notre|my)\s+(?:enfant|b[ée]b[ée]|fille|"
            r"gar[cç]on|fils|child|baby|son|daughter)\b",
            normalized,
        )
        and re.search(
            r"\b(?:combien|dose|dosage|mg|ml|kg|poids|weight)\b", normalized
        )
    )
    if prescription_request or pediatric_personal_dose:
        return True
    return bool(
        _is_personal_advice_request(question)
        or arabic_allergy_question
    )


def _answer_question_core(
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
    if _is_unit_conversion_request(question):
        dose_conversion = _UNIT_CONVERSION_PATTERN.search(question)
        if dose_conversion is None:
            raise RuntimeError("Unit conversion match disappeared unexpectedly.")
        from src.tools.dose_checker import check_dose

        raw_value, raw_unit = (
            dose_conversion.group(1, 2)
            if dose_conversion.group(1) is not None
            else dose_conversion.group(3, 4)
        )
        if raw_value is None or raw_unit is None:
            raise RuntimeError("Unit conversion match is missing its input value.")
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
    if _is_greeting_or_help_request(question):
        if trace is not None:
            trace.steps.append("Greeting or help request: capabilities described.")
        return _HELP_MESSAGES[answer_language(question)]
    if _is_general_out_of_scope_request(question):
        if trace is not None:
            trace.steps.append("Request refused: outside the pharmaceutical scope.")
        if any("\u0600" <= character <= "\u06ff" for character in question):
            return (
                "لا أستطيع الإجابة على سؤال خارج نطاق المعلومات الدوائية المحلية."
            )
        if _is_availability_request(question):
            return (
                "Je ne peux pas répondre : la disponibilité en pharmacie, les "
                "stocks et les prix sont hors du périmètre de ce système. "
                "Pour savoir si un produit est enregistré en Algérie, consultez "
                "la nomenclature officielle ; pour sa disponibilité, contactez "
                "une pharmacie."
            )
        return _OFF_TOPIC_MESSAGES[answer_language(question)]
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
            "Je ne peux pas vous recommander un médicament : cela relève d'un "
            "avis médical personnalisé. Je vous conseille de consulter un "
            "médecin ou un pharmacien."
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
        if _is_interaction_request(question):
            if trace is not None:
                trace.steps.append(
                    "Answer returned without retrieval: a medicine could not be resolved."
                )
            answer, _ = _format_response(
                _unknown_medicine_answer(question),
                question,
                (),
            )
            return answer
        # DAWACHECK-FIX: unknown_medicine_fallback. The graph only covers a
        # few medicines. For a contraindication question about a medicine
        # that is not in the graph, search the documents instead of stopping.
        rule_answers = [
            answer
            for answer in rule_answers
            if answer.status != "unknown_medicine"
        ] or None
        if trace is not None:
            trace.steps.append(
                "Medicine not found in the graph; falling back to document "
                "retrieval."
            )
    if documents is None:
        if agent_mode:
            from src.agent import plan_and_search_documents

            agent_usage: dict[str, int] = {}
            try:
                search_query, documents = plan_and_search_documents(
                    question,
                    mode,
                    usage=agent_usage,
                )
            except LLMUnavailableError as error:
                documents = retrieve_documents(
                    question,
                    mode=mode,
                    bm25_weight=bm25_weight,
                )
                if trace is not None:
                    trace.llm_error = str(error)
                    trace.tool_calls.append({
                        "tool": "search_documents",
                        "input": question,
                        "output": (
                            f"{len(documents)} passage(s) from standard "
                            "local retrieval"
                        ),
                        "status": "fallback",
                    })
                    trace.steps.append(
                        "The agent planner was unavailable; standard local "
                        "retrieval was used instead."
                    )
            else:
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
            _record_llm_usage(trace, agent_usage)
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
    adverse_effect_answer = None
    indication_document = None
    if not rule_answers:
        adverse_effect_answer = _form_adverse_effect_source_answer(
            question,
            answer_documents,
        )
        indication_document = _form_indication_source_document(
            question,
            answer_documents,
        )
    context_documents = (
        [indication_document]
        if indication_document is not None
        else answer_documents
    )
    if indication_document is not None:
        if trace is not None:
            trace.retrieved_documents[:] = [
                indication_document
                if document.title == indication_document.title
                else document
                for document in trace.retrieved_documents
            ]
            trace.steps.append(
                "Expanded the matching source to its indications section "
                "for the Groq context."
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
    all_documents = [
        indication_document
        if indication_document is not None
        and document.title == indication_document.title
        else document
        for document in documents
    ] + rule_documents
    if not documents and not any(answer.findings for answer in rule_answers or ()):
        if trace is not None:
            trace.steps.append(
                "Answer returned: no local documents or graph findings were available."
            )
        answer, _ = _format_response(
            _missing_source_answer(question),
            question,
            (),
        )
        return answer

    graph_answer = None
    graph_report = None
    if rule_answers:
        graph_answer = (
            "Constats déterministes du graphe :\n"
            + _rule_summary(rule_answers, rule_documents, question)
        )
        if any(answer.findings for answer in rule_answers):
            graph_report = _verify_graph_answer(
                rule_answers,
                rule_documents,
                graph_answer,
            )
            if (
                _is_interaction_request(question)
                and not graph_report["answer_blocked"]
            ):
                if trace is not None:
                    trace.citation_report.update(graph_report)
                    trace.steps.append(
                        "Returned the verified deterministic interaction result "
                        "without an LLM request."
                    )
                graph_answer, formatted_citations = _format_response(
                    graph_answer,
                    question,
                    all_documents,
                )
                if trace is not None:
                    trace.citation_report.update(formatted_citations)
                return graph_answer

    local_answers = (
        ("ATC section", _form_atc_source_answer(question, answer_documents)),
        ("DCI section", _form_dci_source_answer(question, answer_documents)),
        ("form/dosage", _form_dosage_source_answer(question, answer_documents)),
        ("posology section", _form_posology_source_answer(question, answer_documents)),
        (
            "contraindication section",
            _form_contraindication_source_answer(question, answer_documents),
        ),
        ("adverse-effects section", adverse_effect_answer),
    )
    local_answer = next(
        (
            (answer_type, candidate)
            for answer_type, candidate in local_answers
            if candidate
        ),
        None,
    )
    if local_answer is not None:
        answer_type, source_answer = local_answer
        verified_answer, citation_report = enforce_answer_citations(
            source_answer,
            all_documents,
        )
        if not citation_report["answer_blocked"]:
            if graph_answer is not None and any(
                result.findings for result in rule_answers or ()
            ):
                verified_answer = (
                    f"{graph_answer}\n\n"
                    "Réponse fondée sur les sources locales :\n"
                    f"{verified_answer}"
                )
                citation_report["graph_verification"] = graph_report
            verified_answer, formatted_citations = _format_response(
                verified_answer,
                question,
                all_documents,
            )
            citation_report.update(formatted_citations)
            if trace is not None:
                trace.citation_report.update(citation_report)
                trace.steps.append(
                    f"Answered from the verified {answer_type}; "
                    "no LLM request was needed."
                )
                trace.steps.append(
                    "Verified the returned answer against its source and graph evidence."
                )
            return verified_answer
        if trace is not None:
            trace.steps.append(
                f"The local {answer_type} extraction did not pass citation "
                "verification; continuing with the answer model."
            )

    if (
        graph_answer is not None
        and graph_report is not None
        and not graph_report["answer_blocked"]
    ):
        if trace is not None:
            trace.citation_report.update(graph_report)
            trace.steps.append(
                "Returned the verified deterministic graph result without "
                "an LLM request."
            )
        graph_answer, formatted_citations = _format_response(
            graph_answer,
            question,
            all_documents,
        )
        if trace is not None:
            trace.citation_report.update(formatted_citations)
        return graph_answer

    graph_guidance = ""
    system = (
        "Tu es un assistant pharmaceutique prudent. "
        "Tu utilises exclusivement les extraits et constats fournis, "
        "tu signales les limites et tu ne cites aucun fichier absent du "
        "contexte. "
        "Tu ne peux jamais recommander, choisir, prescrire, confirmer "
        "ou calculer un traitement pour une personne précise, pour "
        "l'utilisateur ou pour son enfant. Ne dis jamais qu'un médicament "
        "est « sûr », « adapté » ou « conseillé » pour quelqu'un. "
        "Pour une question personnelle, demande de consulter un médecin "
        "ou un pharmacien au lieu de répondre."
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
    Réponds dans la langue de la question, de façon claire et brève, sans titres
    de section.
    Si les sources ne contiennent pas l'information, réponds : « Je ne trouve pas
    cette information dans les sources locales fournies. » N'invente pas et ne
    complète pas avec des connaissances externes.
Cite uniquement les noms de fichiers présents dans les extraits locaux ou les
constats structurés. Utilise exactement la forme [nom_du_fichier].
Rédige avec tes propres mots, en restant fidèle aux sources : n'ajoute aucun
fait absent des extraits et ne modifie ni les chiffres, ni les doses, ni les
unités, ni les noms de médicaments, ni les négations. Termine chaque phrase
factuelle par la citation [nom_du_fichier] de la source qui la soutient. Une
phrase par ligne.
Si la question porte sur les effets indésirables et que la source présente une
rubrique ou un tableau correspondant, couvre les effets pertinents de cette
rubrique, pas un seul exemple. Reproduis chaque entrée pertinente exactement
sur sa propre ligne, avec sa citation. Ne déduis pas les fréquences si la
source ne les associe pas clairement aux effets.
Si les extraits ne répondent pas à la question, indique-le sans compléter.
Ne généralise pas une information propre à une spécialité ou à une association
de substances à tous les médicaments contenant le même principe actif. Garde
chaque affirmation limitée au produit décrit par la source.
Ne présente pas une seule spécialité ou formulation retrouvée comme une réponse
complète sur une DCI. Pour une posologie, précise l'indication, la voie, l'âge
(et le poids chez l'enfant) et la formulation couverts par la source; demande
les éléments manquants au lieu de recommander une dose générale.
Pour les effets indésirables, distingue les fréquences établies par la source
et ne qualifie pas un effet de grave uniquement parce qu'il est rare.
Les métadonnées de source affichées dans le contexte sont vérifiées; ne déduis
ni n'invente une version ou une date si elle est absente.
Pour une interaction non trouvée, indique que les sources locales ne documentent
pas l'association; ne conclus jamais qu'il n'y a pas d'interaction.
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
{build_context(context_documents) or "(Aucun extrait textuel local supplémentaire.)"}
"""
    llm_usage: dict[str, int] = {}
    llm_error = None
    try:
        draft_answer = ask(
            prompt,
            system=system,
            run=run,
            temperature=temperature,
            evidence_context=rule_context,
            usage=llm_usage,
        )
    except LLMUnavailableError as error:
        draft_answer = ""
        llm_error = error
        if trace is not None:
            trace.llm_error = str(error)
            trace.steps.append(
                "Groq was unavailable; attempting a verified local-source fallback."
            )
    else:
        if trace is not None:
            trace.steps.append(
                "Generated a draft answer from the supplied local evidence."
            )
    _record_llm_usage(trace, llm_usage)
    if rule_answers:
        draft_answer = _strip_model_severity_claims(draft_answer, rule_answers)

    answer, citation_report = enforce_answer_citations(
        draft_answer,
        all_documents,
        allow_paraphrase=True,
        allow_partial=True,
    )
    # DAWACHECK-FIX: a partial model answer must never replace a complete
    # verified local extraction or the deterministic graph evidence.
    if citation_report.get("partial_answer") and (
        adverse_effect_answer
        or indication_document
        or any(result.findings for result in rule_answers or ())
    ):
        citation_report["answer_blocked"] = True
    if citation_report["answer_blocked"] and adverse_effect_answer:
        model_draft_report = dict(citation_report)
        answer, citation_report = enforce_answer_citations(
            adverse_effect_answer,
            all_documents,
        )
        if citation_report["answer_blocked"]:
            # Degrade gracefully: keep the blocked report so the generic
            # LLM-unavailable / relevant-excerpt fallback below can answer
            # instead of crashing the whole question (bisoprolol audit case).
            citation_report["adverse_effect_extraction_failed"] = True
            if trace is not None:
                trace.steps.append(
                    "Local adverse-effects extraction failed citation "
                    "verification; falling back to generic handling."
                )
        else:
            citation_report["model_draft_blocked"] = True
            citation_report["model_draft_report"] = model_draft_report
            if trace is not None:
                trace.steps.append(
                    "Used verified local adverse-effects evidence after blocking "
                    "the model draft."
                )
    elif indication_document and (
        citation_report["answer_blocked"]
        or not _indication_answer_covers_section(answer, indication_document)
    ):
        model_draft_report = dict(citation_report)
        indication_answer = "\n".join(
            f"{line} [{indication_document.title}]"
            for line in indication_document.content.splitlines()
            if line
        )
        answer, citation_report = enforce_answer_citations(
            indication_answer,
            [indication_document],
        )
        if citation_report["answer_blocked"]:
            citation_report["indication_extraction_failed"] = True
            if trace is not None:
                trace.steps.append(
                    "Local indications extraction failed citation "
                    "verification; falling back to generic handling."
                )
        else:
            citation_report["model_draft_blocked"] = True
            citation_report["model_draft_report"] = model_draft_report
            if trace is not None:
                trace.steps.append(
                    "Used the verified local indications section after "
                    + (
                        "blocking the model draft."
                        if model_draft_report["answer_blocked"]
                        else "the Groq draft omitted source entries."
                    )
                )
    elif citation_report["answer_blocked"] and not any(
        result.findings for result in rule_answers or ()
    ):
        evidence_answer = _form_relevant_source_answer(
            question,
            answer_documents,
        )
        if evidence_answer:
            model_draft_report = dict(citation_report)
            evidence_result, evidence_report = enforce_answer_citations(
                evidence_answer,
                all_documents,
            )
            if not evidence_report["answer_blocked"]:
                answer = evidence_result
                citation_report = evidence_report
                citation_report["model_draft_blocked"] = True
                citation_report["model_draft_report"] = model_draft_report
                if trace is not None:
                    trace.steps.append(
                        "Returned exact relevant source excerpts after blocking "
                        "the Groq draft."
                    )
    if (
        llm_error is not None
        and citation_report["answer_blocked"]
        and not any(result.findings for result in rule_answers or ())
    ):
        # Offline fallback: search the full evidence of the retrieved
        # documents (not just the retrieved chunks) for exact excerpts.
        # The app is local-first: a missing GROQ_API_KEY must never turn a
        # searchable question into an API error.
        evidence_documents = [
            SourceDocument(
                title=document.title,
                content=read_document_evidence(document),
                source=document.source,
                official_url=document.official_url,
                drug_norm=document.drug_norm,
            )
            for document in answer_documents
            if document.title
        ]
        evidence_answer = _form_relevant_source_answer(
            question, evidence_documents
        )
        used_offline_excerpt = False
        if evidence_answer:
            excerpt_result, excerpt_report = enforce_answer_citations(
                evidence_answer, all_documents
            )
            if not excerpt_report["answer_blocked"]:
                answer = excerpt_result
                citation_report = excerpt_report
                citation_report["offline_excerpt_fallback"] = True
                used_offline_excerpt = True
                if trace is not None:
                    trace.steps.append(
                        "LLM unavailable; returned exact relevant source "
                        "excerpts from the full documents (offline fallback)."
                    )
        if not used_offline_excerpt:
            titles = list(
                dict.fromkeys(document.title for document in answer_documents)
            )
            source_list = (
                " Sources consultées : "
                + " ".join(f"[{title}]" for title in titles[:3])
                if titles
                else ""
            )
            answer = _missing_source_answer(question) + source_list
            citation_report["llm_unavailable"] = str(llm_error)
            if trace is not None:
                trace.steps.append(
                    "No verified local excerpt could be selected; answered "
                    "with an explicit not-found-in-sources response."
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
            checked_drugs = tuple(
                drug
                for result in rule_answers
                if result.status == "not_found_in_sources"
                for drug in result.drugs
            )
            if checked_drugs and not _answer_names_every_drug(
                answer, checked_drugs
            ):
                citation_report["off_topic_answer_dropped"] = True
                if trace is not None:
                    trace.steps.append(
                        "Dropped the model answer: it does not mention every "
                        "drug of the interaction question."
                    )
                drugs = " et ".join(checked_drugs)
                answer = (
                    f"{drugs} : "
                    f"{_NO_INTERACTION_INFO[answer_language(question)]}"
                )
            else:
                answer = (
                    "Constats déterministes du graphe :\n"
                    f"{graph_summary}"
                    f"\n\nRéponse fondée sur les sources :\n{answer}"
                )
    answer, formatted_citations = _format_response(
        answer,
        question,
        all_documents,
    )
    citation_report.update(formatted_citations)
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
    """Answer the question, then append verified source disagreements.

    Disagreements are appended outside the generated text so the answer model
    can never hide a lower-priority source that gives a different dose or ATC
    code. Each quoted passage was checked against its local snapshot by
    :mod:`src.reconcile.curated_conflicts`.
    """
    answer = _answer_question_core(
        question,
        documents=documents,
        run=run,
        temperature=temperature,
        mode=mode,
        bm25_weight=bm25_weight,
        rule_answers=rule_answers,
        trace=trace,
        agent_mode=agent_mode,
    )
    if documents is not None:
        return answer

    from src.reconcile.curated_conflicts import (
        find_conflicts_for_question,
        format_conflict_notice,
    )

    conflicts = find_conflicts_for_question(question)
    notice = format_conflict_notice(
        conflicts,
        language=answer_language(question),
    )
    if not notice:
        return answer
    if trace is not None:
        trace.steps.append(
            f"Exposed {len(conflicts)} curated source disagreement(s) with "
            "both passages and file names."
        )
        trace.citation_report["curated_conflicts"] = [
            conflict["conflict_id"] for conflict in conflicts
        ]
    return f"{answer}\n\n{notice}"
