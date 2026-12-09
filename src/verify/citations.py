"""Verify and enforce source citations on answers against retrieved sources."""

from __future__ import annotations

import re
from collections.abc import Iterable


CITATION_PATTERN = re.compile(r"\[([^\[\]]+)\]|【([^【】]+)】")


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


def enforce_answer_citations(
    answer: str,
    documents: Iterable[object],
    *,
    strict_ungrounded: bool = False,
) -> tuple[str, dict[str, object]]:
    """Ensure answers include valid source citations and flag/block ungrounded outputs.

    Returns ``(processed_answer, report)`` where ``report`` records ``cited``,
    ``verified``, ``unsupported``, ``citation_appended``, and ``ungrounded_flagged``.
    """
    doc_list = list(documents)
    available_titles = _unique_non_empty(
        str(getattr(document, "title", "")) for document in doc_list
    )
    check = verify_citations(answer, doc_list)
    cited = check["cited"]
    verified = _unique_non_empty(check["verified"])
    unsupported = _unique_non_empty(check["unsupported"])

    citation_appended = False
    ungrounded_flagged = bool(unsupported) or not cited
    cleaned = answer.strip()

    if unsupported and strict_ungrounded:
        raise ValueError(f"Ungrounded citations detected: {', '.join(unsupported)}")

    if not cited and available_titles:
        citation_tag = " ".join(f"[{title}]" for title in available_titles[:3])
        cleaned = f"{cleaned} {citation_tag}".strip() if cleaned else citation_tag
        citation_appended = True
    elif not cited and not available_titles:
        ungrounded_flagged = True
        flag_note = "[Non sourcé — aucune source vérifiée fournie]"
        cleaned = f"{cleaned}\n\n{flag_note}".strip() if cleaned else flag_note

    if unsupported:
        ungrounded_flagged = True

    post_check = verify_citations(cleaned, doc_list)
    report: dict[str, object] = {
        "cited": post_check["cited"],
        "verified": _unique_non_empty(post_check["verified"]),
        "unsupported": _unique_non_empty(post_check["unsupported"]),
        "citation_appended": citation_appended,
        "ungrounded_flagged": ungrounded_flagged,
    }
    return cleaned, report