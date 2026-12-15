"""Verify and enforce source citations on answers against retrieved sources."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from pathlib import Path


CITATION_PATTERN = re.compile(r"\[([^\[\]]+)\]|【([^【】]+)】")
CLAIM_SEPARATOR = re.compile(
    r"(?i:(?<!par ex\.)(?<!pdre\.)(?<!solv\.)(?<!sol\.)(?<!inj\.)"
    r"(?<=[.!?])\s+)"
)
QUOTED_TEXT_PATTERN = re.compile(r"[«“\"]\s*(.+?)\s*[»”\"]", re.DOTALL)
SOURCE_SENTENCE_BREAKS = re.compile(
    r"(?i:(?<!par ex\.)(?<!pdre\.)(?<!solv\.)(?<!sol\.)(?<!inj\.)"
    r"(?<=[.!?])\s+)|\n{2,}|\n+(?=[A-ZÀ-ÖØ-Þ])"
    r"|\n+(?=[ \t]*[•*+\-]\s+)"
)
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _unique_non_empty(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in values:
        item = raw.strip()
        if item and item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def verify_citations(answer: str, documents: Iterable[object]) -> dict[str, list[str]]:
    retrieved_titles = {
        str(getattr(document, "title", "")).strip()
        for document in documents
        if str(getattr(document, "title", "")).strip()
    }
    cited = [
        (square_bracket or full_width_bracket).strip()
        for square_bracket, full_width_bracket in CITATION_PATTERN.findall(answer)
        if (square_bracket or full_width_bracket).strip()
    ]
    verified = [name for name in cited if name in retrieved_titles]
    unsupported = [name for name in cited if name not in retrieved_titles]
    return {
        "cited": cited,
        "verified": verified,
        "unsupported": unsupported,
    }


def _tokens(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFC", text).casefold()
    normalized = re.sub(r"(?<=\d)(?=[a-zµμ])", " ", normalized)
    return re.findall(r"[^\W_]+", normalized, flags=re.UNICODE)


NEGATIONS = {
    "non", "ne", "pas", "sans", "jamais", "aucun", "aucune", "contre",
    "not", "no", "never", "without", "déconseillé", "déconseillée",
}


def _norm_title(text: str) -> str:
    """Make 'Doliprane\u202f2.4%.txt' equal to 'Doliprane 2.4%.txt'."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(text))).strip()


def _numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)?", text)}


_UNIT = r"(mg|g|kg|µg|μg|mcg|ug|ml|l|ui|h|heures?|jours?|mois|ans)"
_NUM_UNIT = re.compile(r"(\d+(?:[.,]\d+)?)\s*" + _UNIT + r"\b", re.IGNORECASE)


def _flat(text: str) -> str:
    return re.sub(r"[\u202f\u00a0\s]+", " ", text)


def _number_unit_pairs(text: str) -> set[tuple[str, str]]:
    return {
        (n.replace(",", "."), u.lower().replace("μ", "µ"))
        for n, u in _NUM_UNIT.findall(_flat(text))
    }


def _pairs_close(pairs: set, text: str, span: int = 70) -> bool:
    """All number+unit pairs of a claim must sit within `span` characters of
    each other in the source (stops '240 mg' + '5 ml' mixed from a dose table)."""
    flat = _flat(text)
    where: dict = {}
    for m in _NUM_UNIT.finditer(flat):
        key = (m.group(1).replace(",", "."), m.group(2).lower().replace("μ", "µ"))
        where.setdefault(key, []).append(m.start())
    if not all(k in where for k in pairs):
        return False
    keys = list(pairs)
    return any(
        all(any(abs(q - p0) <= span for q in where[k]) for k in keys[1:])
        for p0 in where[keys[0]]
    )


def _loosely_supported(claim: str, evidence: str, min_overlap: float = 0.6) -> bool:
    """Accept a cited paraphrase only if, around the source sentence that best
    matches it: (1) negations agree, (2) every number appears, (3) every
    number+unit pair (120 mg, 5 ml...) appears, (4) most content words appear."""
    claim_tokens = _tokens(claim)
    content = [t for t in claim_tokens if len(t) > 3 or t.isdigit()]
    if len(content) < 3:
        return False
    sentences = [x for x in SOURCE_SENTENCE_BREAKS.split(evidence) if x.strip()]
    if not sentences:
        return False
    cset = set(content)
    claim_nums = _numbers(claim)
    claim_pairs = _number_unit_pairs(claim)

    def score(sentence: str) -> int:
        return len(cset & set(_tokens(sentence)))

    # A number may support a paraphrase only when it occurs in the same
    # sentence as the claim's other content words.  Looking for a number
    # anywhere in the document previously let "1000 mg per vial" support
    # "maximum dose 1000 mg per day" when the actual maximum was 300 mg.
    if claim_pairs:
        anchors = [
            i for i, x in enumerate(sentences)
            if claim_pairs <= _number_unit_pairs(x)
        ]
    elif claim_nums:
        anchors = [
            i for i, x in enumerate(sentences)
            if claim_nums <= _numbers(_flat(x))
        ]
    else:
        anchors = list(range(len(sentences)))
    if not anchors:
        return False
    best = max(anchors, key=lambda i: score(sentences[i]))
    if score(sentences[best]) == 0:
        return False
    if NEGATIONS.intersection(_tokens(sentences[best])) != NEGATIONS.intersection(
        claim_tokens
    ):
        return False
    # For any claim carrying a number, the anchor sentence itself must also
    # contain most of the claim's content words.  Otherwise the number was
    # borrowed from an unrelated administrative or storage sentence.
    if claim_nums and score(sentences[best]) / len(content) < 0.5:
        return False
    # every number must exist in the cited document; every number+unit pair
    # must also be close together in the anchor area
    if not claim_nums <= _numbers(_flat(evidence)):
        return False
    near = " ".join(sentences[max(0, best - 8): best + 9])
    if claim_pairs and not _pairs_close(claim_pairs, near):
        return False
    context = near + " " + " ".join(sentences[:12])
    words = set(_tokens(context))
    return sum(1 for t in content if t in words) / len(content) >= min_overlap


def _contains_exact_claim(claim: str, evidence: str) -> bool:
    claim_tokens = _tokens(claim)
    if not claim_tokens:
        return False
    if any(
        _tokens(sentence) == claim_tokens
        for sentence in SOURCE_SENTENCE_BREAKS.split(evidence)
        if sentence.strip()
    ):
        return True
    if any(
        _tokens(line) == claim_tokens
        for line in evidence.splitlines()
        if line.strip()
    ):
        return True

    incomplete_endings = {
        "a",
        "and",
        "avec",
        "de",
        "des",
        "du",
        "et",
        "for",
        "in",
        "of",
        "ou",
        "to",
        "with",
    }
    previous = ""
    for raw_line in evidence.splitlines():
        line = raw_line.strip()
        if not line:
            previous = ""
            continue
        if previous:
            previous_words = _tokens(previous)
            continues = (
                not previous.rstrip().endswith((".", "!", "?", ";", ":"))
                and (
                    line[0].islower()
                    or line.startswith(("(", ","))
                    or bool(previous_words and previous_words[-1] in incomplete_endings)
                )
            )
            if continues:
                previous = f"{previous} {line}"
                if any(
                    _tokens(sentence.strip()) == claim_tokens
                    for sentence in CLAIM_SEPARATOR.split(previous)
                ):
                    return True
                continue
        previous = line
    return False


def read_document_evidence(document: object) -> str:
    """Return local source text for an already-retrieved document."""
    excerpt = str(getattr(document, "content", ""))
    source = str(getattr(document, "source", "")).strip()
    if not source:
        return excerpt

    source_path = Path(source)
    if not source_path.is_absolute():
        source_path = PROJECT_ROOT / source_path
    try:
        resolved_source = source_path.resolve(strict=True)
    except FileNotFoundError:
        return excerpt

    allowed_roots = (
        (PROJECT_ROOT / "data" / "text").resolve(),
        (PROJECT_ROOT / "data" / "text_clean").resolve(),
    )
    if not any(resolved_source.is_relative_to(root) for root in allowed_roots):
        return excerpt
    return resolved_source.read_text(encoding="utf-8")


def _recover_exact_source_sentences(
    unsupported_claims: list[dict[str, object]],
    document_evidence: list[tuple[object, str]],
) -> list[tuple[str, str]]:
    recovered: list[tuple[str, str]] = []
    for unsupported in unsupported_claims:
        claim = str(unsupported.get("claim", ""))
        fragments = [
            match.group(1)
            for match in QUOTED_TEXT_PATTERN.finditer(claim)
        ]
        fragments.append(claim)
        cited_titles = _unique_non_empty(
            str(title) for title in unsupported.get("cited", [])
        )
        matching_documents = (
            [
                (document, evidence)
                for document, evidence in document_evidence
                if str(getattr(document, "title", "")).strip() in cited_titles
            ]
            if cited_titles
            else document_evidence
        )
        if not matching_documents:
            continue

        for fragment in fragments:
            fragment_tokens = _tokens(fragment)
            if len(fragment_tokens) < 5:
                continue
            match = None
            for document, evidence in matching_documents:
                title = str(getattr(document, "title", "")).strip()
                for sentence in SOURCE_SENTENCE_BREAKS.split(evidence):
                    sentence_tokens = _tokens(sentence)
                    width = len(fragment_tokens)
                    if any(
                        sentence_tokens[index:index + width] == fragment_tokens
                        for index in range(len(sentence_tokens) - width + 1)
                    ):
                        match = (re.sub(r"\s+", " ", sentence).strip(), title)
                        break
                if match is not None:
                    break
            if match is not None:
                recovered.append(match)
                break
    return recovered


def _recover_quoted_source_sentences(
    answer: str,
    document_evidence: list[tuple[object, str]],
) -> list[tuple[str, str]]:
    recovered: list[tuple[str, str]] = []
    for quotation in QUOTED_TEXT_PATTERN.finditer(answer):
        fragment_tokens = _tokens(quotation.group(1))
        if len(fragment_tokens) < 5:
            continue
        for document, evidence in document_evidence:
            title = str(getattr(document, "title", "")).strip()
            for sentence in SOURCE_SENTENCE_BREAKS.split(evidence):
                sentence_tokens = _tokens(sentence)
                width = len(fragment_tokens)
                if any(
                    sentence_tokens[index:index + width] == fragment_tokens
                    for index in range(len(sentence_tokens) - width + 1)
                ):
                    match = (re.sub(r"\s+", " ", sentence).strip(), title)
                    if title and match not in recovered:
                        recovered.append(match)
                    break
    return recovered


def verify_claim_support(
    answer: str,
    documents: Iterable[object],
    allow_paraphrase: bool = False,
) -> tuple[str, dict[str, object]]:
    """Keep only claims that exactly occur in their retrieved source text.

    Local source files are checked only for documents already retrieved by the
    caller. An uncited exact quotation can receive its matching citation.
    """
    doc_list = list(documents)
    document_evidence = [
        (document, read_document_evidence(document)) for document in doc_list
    ]
    document_titles = {
        str(getattr(document, "title", "")).strip()
        for document in doc_list
        if str(getattr(document, "title", "")).strip()
    }
    checked = 0
    supported = 0
    appended = False
    removed_unsupported_citations: list[str] = []
    unsupported_claims: list[dict[str, object]] = []
    processed: list[str] = []

    for line in answer.splitlines():
        explicit_citations = _unique_non_empty(
            square or full_width
            for square, full_width in CITATION_PATTERN.findall(line)
        )
        _title_map = {_norm_title(t): t for t in document_titles}
        explicit_citations = [
            _title_map.get(_norm_title(c), c) for c in explicit_citations
        ]
        without_citations = re.sub(
            r"\s+([.!?,;:])",
            r"\1",
            CITATION_PATTERN.sub("", line),
        ).strip()
        prefix_match = re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)", without_citations)
        prefix = prefix_match.group(0) if prefix_match else ""
        content = without_citations[len(prefix):].strip()
        if not content:
            if explicit_citations:
                removed_unsupported_citations.extend(
                    citation
                    for citation in explicit_citations
                    if citation not in document_titles
                )
            continue
        # Section headings are not factual claims: they must never block an
        # answer (DAWACHECK-FIX: skip_headings).
        if re.fullmatch(
            r"(?i)\W*(?:r[ée]ponse(?:\s+courte)?|explication|short\s+answer|"
            r"explanation|answer|الإجابة|الاجابة|الشرح)\W*",
            content,
        ):
            continue

        sentences = [
            sentence.strip()
            for sentence in CLAIM_SEPARATOR.split(content)
            if sentence.strip()
        ]
        for sentence in sentences:
            checked += 1
            matching_documents = [
                document
                for document, evidence in document_evidence
                if _contains_exact_claim(
                    sentence,
                    evidence,
                )
            ]
            if allow_paraphrase and not matching_documents and explicit_citations:
                matching_documents = [
                    document
                    for document, evidence in document_evidence
                    if str(getattr(document, "title", "")).strip()
                    in explicit_citations
                    and _loosely_supported(sentence, evidence)
                ]
            cited_matches = [
                document
                for document in matching_documents
                if str(getattr(document, "title", "")).strip()
                in explicit_citations
            ]
            selected = cited_matches or matching_documents[:1]
            selected_titles = _unique_non_empty(
                str(getattr(document, "title", "")) for document in selected
            )
            if not selected_titles:
                unsupported_claims.append({
                    "claim": sentence,
                    "cited": explicit_citations,
                })
                removed_unsupported_citations.extend(
                    citation
                    for citation in explicit_citations
                )
                continue

            supported += 1
            if not cited_matches:
                appended = True
            removed_unsupported_citations.extend(
                citation
                for citation in explicit_citations
                if citation not in selected_titles
            )
            processed.append(
                f"{prefix}{sentence} "
                + " ".join(f"[{title}]" for title in selected_titles)
            )

    cleaned = "\n".join(processed).strip()
    if not answer.strip():
        unsupported_claims.append({
            "claim": "",
            "cited": [],
            "reason": "empty_model_response",
        })
    citation_check = verify_citations(cleaned, doc_list)
    report: dict[str, object] = {
        "claims_checked": checked,
        "claims_supported": supported,
        "unsupported_claims": unsupported_claims,
        "cited": citation_check["cited"],
        "verified": _unique_non_empty(citation_check["verified"]),
        "unsupported": citation_check["unsupported"],
        "citation_appended": appended,
        "unsupported_citations_removed": _unique_non_empty(
            removed_unsupported_citations
        ),
        "ungrounded_flagged": bool(unsupported_claims),
    }
    return cleaned, report


def enforce_answer_citations(
    answer: str,
    documents: Iterable[object],
    *,
    strict_ungrounded: bool = False,
    allow_paraphrase: bool = False,
    allow_partial: bool = False,
) -> tuple[str, dict[str, object]]:
    """Require verbatim source support and valid citations for every claim.

    Unsupported claim sentences are blocked unless ``strict_ungrounded`` asks
    the caller to handle them as an exception.
    """
    doc_list = list(documents)
    cleaned, report = verify_claim_support(answer, doc_list)
    recovered_count = 0
    if report["unsupported_claims"]:
        document_evidence = [
            (document, read_document_evidence(document)) for document in doc_list
        ]
        recovered_claims = _recover_exact_source_sentences(
            report["unsupported_claims"],
            document_evidence,
        )
        if recovered_claims and len(recovered_claims) == len(
            report["unsupported_claims"]
        ):
            recovered_pairs = list(dict.fromkeys(recovered_claims))
            for quoted_sentence in _recover_quoted_source_sentences(
                answer,
                document_evidence,
            ):
                if quoted_sentence not in recovered_pairs:
                    recovered_pairs.append(quoted_sentence)
            recovered_answer = "\n".join(
                f"{sentence} [{title}]"
                for sentence, title in recovered_pairs
            )
            recovered_cleaned, recovered_report = verify_claim_support(
                recovered_answer,
                doc_list,
            )
            if not recovered_report["unsupported_claims"]:
                cleaned, report = recovered_cleaned, recovered_report
                recovered_count = len(recovered_pairs)
    if report["unsupported_claims"] and allow_paraphrase:
        # last resort: cited paraphrase with same numbers and negations
        para_cleaned, para_report = verify_claim_support(
            answer, doc_list, allow_paraphrase=True
        )
        if not para_report["unsupported_claims"]:
            cleaned, report = para_cleaned, para_report
            report["paraphrase_accepted"] = True
        elif (
            allow_partial
            and para_report["claims_supported"] > report["claims_supported"]
        ):
            # DAWACHECK-FIX: keep the paraphrased claims that did verify.
            cleaned, report = para_cleaned, para_report
            report["paraphrase_accepted"] = True
    unsupported_claims = report["unsupported_claims"]
    if (
        unsupported_claims
        and allow_partial
        and not strict_ungrounded
        and report["claims_supported"] > 0
    ):
        # DAWACHECK-FIX: partial_answer_block. Keep the sentences that were
        # verified and drop only the unverifiable ones, instead of replacing
        # the whole answer by a refusal.
        report["answer_blocked"] = False
        report["partial_answer"] = True
        report["dropped_claims"] = unsupported_claims
        report["source_sentences_recovered"] = recovered_count
        cleaned = (
            f"{cleaned}\n\n"
            "Certaines affirmations n'ont pas pu être vérifiées dans les "
            "sources et ont été retirées de cette réponse."
        )
        return cleaned, report
    if unsupported_claims:
        if strict_ungrounded:
            raise ValueError("Unsupported claims were detected in the answer.")
        titles = _unique_non_empty(
            str(getattr(document, "title", "")) for document in doc_list
        )
        if titles:
            citations = " ".join(f"[{title}]" for title in titles[:3])
            cleaned = (
                "Je ne peux pas fournir cette réponse : les affirmations du "
                "brouillon ne sont pas des citations textuelles vérifiées. "
                f"Sources consultées, à vérifier : {citations}"
            )
        else:
            cleaned = (
                "Je ne peux pas fournir cette réponse : aucune source locale "
                "ne permet de vérifier ses affirmations. Non sourcé."
            )
        report["answer_blocked"] = True
        report["cited"] = verify_citations(cleaned, doc_list)["cited"]
        report["verified"] = verify_citations(cleaned, doc_list)["verified"]
        report["unsupported"] = verify_citations(cleaned, doc_list)["unsupported"]
    else:
        report["answer_blocked"] = False
    report["source_sentences_recovered"] = recovered_count
    return cleaned, report