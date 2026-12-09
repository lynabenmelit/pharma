"""Verify and enforce source citations on answers against retrieved sources."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable


CITATION_PATTERN = re.compile(r"\[([^\[\]]+)\]|【([^【】]+)】")
CLAIM_SEPARATOR = re.compile(r"(?<=[.!?])\s+")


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
    return re.findall(r"[^\W_]+", normalized, flags=re.UNICODE)


def _contains_exact_claim(claim: str, evidence: str) -> bool:
    claim_tokens = _tokens(claim)
    if not claim_tokens:
        return False
    return any(
        _tokens(sentence) == claim_tokens
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", evidence)
        if sentence.strip()
    )


def verify_claim_support(
    answer: str,
    documents: Iterable[object],
) -> tuple[str, dict[str, object]]:
    """Keep only claim sentences that exactly occur in a cited evidence excerpt.

    An uncited exact quotation can receive its matching source citation. Claims
    that are not verbatim evidence are reported for blocking by the caller.
    """
    doc_list = list(documents)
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

        sentences = [
            sentence.strip()
            for sentence in CLAIM_SEPARATOR.split(content)
            if sentence.strip()
        ]
        for sentence in sentences:
            checked += 1
            matching_documents = [
                document
                for document in doc_list
                if _contains_exact_claim(
                    sentence,
                    str(getattr(document, "content", "")),
                )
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
) -> tuple[str, dict[str, object]]:
    """Require verbatim source support and valid citations for every claim.

    Unsupported claim sentences are blocked unless ``strict_ungrounded`` asks
    the caller to handle them as an exception.
    """
    doc_list = list(documents)
    cleaned, report = verify_claim_support(answer, doc_list)
    unsupported_claims = report["unsupported_claims"]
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
    return cleaned, report