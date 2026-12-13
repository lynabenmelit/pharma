"""Verify and expose the manually annotated source disagreements.

The repository's structural conflict detector only sees duplicate provenance
rows and contradictory graph triples.  The specification also requires real
disagreements between documents (dose ceilings, ATC codes, indication scope).
Those are annotated by hand in ``data/conflicts_curated.csv`` and every quoted
passage is checked against the local snapshot before it is reported.
"""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections.abc import Sequence
from datetime import date
from functools import lru_cache
from pathlib import Path

from src.normalize.units import norm_name
from src.source_policy import source_priority

ROOT = Path(__file__).resolve().parents[2]
CURATED = ROOT / "data" / "conflicts_curated.csv"
REPORT = ROOT / "reports" / "source_conflicts_curated.json"
NOMENCLATURE = ROOT / "data" / "medicaments_clean.csv"

REQUIRED_FIELDS = (
    "conflict_id",
    "dci",
    "kind",
    "topic",
    "source_a",
    "source_a_file",
    "source_a_locator",
    "source_a_passage",
    "source_a_value",
    "source_b",
    "source_b_file",
    "source_b_locator",
    "source_b_passage",
    "source_b_value",
    "same_scope",
    "selected_source",
    "resolution",
    "reviewer",
    "reviewed_on",
    "notes",
)

ATC_PATTERN = re.compile(r"\b[A-Z]\d{2}[A-Z]{2}\d{2}\b")
NUMBER_PATTERN = re.compile(r"\d+(?:[.,]\d+)?")


def _clean_text(value: object) -> str:
    text = unicodedata.normalize("NFC", "" if value is None else str(value))
    text = (
        text.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u00a0", " ")
    )
    return re.sub(r"\s+", " ", text).strip()


def _passage_in_text(path: Path, passage: str) -> bool:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return _clean_text(passage).casefold() in _clean_text(text).casefold()


def _table_locator(locator: str) -> tuple[str, str]:
    match = re.fullmatch(r"row:(.+)\|column:(.+)", locator.strip())
    if match is None:
        raise ValueError(f"Invalid table locator: {locator!r}")
    return match.group(1).strip(), match.group(2).strip()


def _passage_in_table(path: Path, locator: str, passage: str) -> bool:
    import pandas as pd

    row_key, column_key = _table_locator(locator)
    frame = pd.read_excel(path)
    columns = {norm_name(column): column for column in frame.columns}
    normalized_column = norm_name(column_key)
    if normalized_column not in columns:
        return False
    dci_column = next(
        (
            column
            for column in frame.columns
            if norm_name(column).startswith("dci")
        ),
        None,
    )
    if dci_column is None:
        return False
    wanted_row = norm_name(row_key)
    wanted_column = columns[normalized_column]
    for _, row in frame.iterrows():
        if norm_name(row[dci_column]) != wanted_row:
            continue
        return norm_name(row[wanted_column]) == norm_name(passage)
    return False


def _passage_exists(path: Path, locator: str, passage: str) -> bool:
    if not path.is_file():
        return False
    if path.suffix.casefold() == ".xlsx":
        try:
            return _passage_in_table(path, locator, passage)
        except (ValueError, KeyError):
            return False
    return _passage_in_text(path, passage)


def _numbers(text: str) -> list[str]:
    return NUMBER_PATTERN.findall(_clean_text(text))


def _numbers_are_quoted(value: str, passage: str) -> list[str]:
    available = set(_numbers(passage))
    return [number for number in _numbers(value) if number not in available]


def load_curated(path: Path = CURATED) -> list[dict[str, str]]:
    if not path.is_file():
        raise FileNotFoundError(f"Curated conflicts file not found: {path}")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        for field in REQUIRED_FIELDS:
            row[field] = _clean_text(row.get(field, ""))
    return rows


def validate_curated(
    path: Path = CURATED,
) -> tuple[list[dict[str, object]], list[str]]:
    """Return annotated conflicts enriched with verification metadata."""
    rows = load_curated(path)
    errors: list[str] = []
    verified: list[dict[str, object]] = []
    seen_ids: set[str] = set()

    for row in rows:
        error_count_before = len(errors)
        conflict_id = row["conflict_id"] or f"row-{len(verified) + 1}"
        if conflict_id in seen_ids:
            errors.append(f"{conflict_id}: duplicate conflict_id")
        seen_ids.add(conflict_id)

        for field in REQUIRED_FIELDS:
            if not row[field]:
                errors.append(f"{conflict_id}: missing {field}")

        if row["same_scope"] not in {"yes", "no", "partial"}:
            errors.append(f"{conflict_id}: invalid same_scope")

        if row["selected_source"] not in {"a", "b", "both"}:
            errors.append(f"{conflict_id}: invalid selected_source")

        for side in ("a", "b"):
            path_value = ROOT / row[f"source_{side}_file"]
            passage = row[f"source_{side}_passage"]
            if not _passage_exists(
                path_value,
                row[f"source_{side}_locator"],
                passage,
            ):
                errors.append(
                    f"{conflict_id}: source_{side} passage not found verbatim "
                    f"in {row[f'source_{side}_file']}"
                )

        if row["kind"] == "atc_code":
            for side in ("a", "b"):
                codes = ATC_PATTERN.findall(row[f"source_{side}_value"])
                if len(codes) != 1:
                    errors.append(
                        f"{conflict_id}: source_{side}_value is not one ATC code"
                    )
                    continue
                if codes[0] not in ATC_PATTERN.findall(
                    row[f"source_{side}_passage"]
                ):
                    errors.append(
                        f"{conflict_id}: ATC code {codes[0]} is not in the "
                        f"source_{side} passage"
                    )
            if row["source_a_value"].casefold() == row["source_b_value"].casefold():
                errors.append(f"{conflict_id}: the two ATC values are identical")
        else:
            for side in ("a", "b"):
                missing = _numbers_are_quoted(
                    row[f"source_{side}_value"],
                    row[f"source_{side}_passage"],
                )
                if missing:
                    errors.append(
                        f"{conflict_id}: numbers {missing} from source_{side}_value "
                        "are not verbatim in its passage"
                    )

        if row["selected_source"] in {"a", "b"}:
            selected = row[f"source_{row['selected_source']}_passage"]
            other_side = "b" if row["selected_source"] == "a" else "a"
            selected_rank = source_priority(row[f"source_{row['selected_source']}"])
            other_rank = source_priority(row[f"source_{other_side}"])
            if selected_rank > other_rank:
                errors.append(
                    f"{conflict_id}: selected source is less authoritative "
                    f"({selected_rank}) than the flagged source ({other_rank})"
                )
            if not selected:
                errors.append(f"{conflict_id}: selected passage is empty")

        selected_source = row["selected_source"]
        if selected_source == "a":
            selected_value = row["source_a_value"]
            flagged_source = row["source_b"]
            flagged_value = row["source_b_value"]
        elif selected_source == "b":
            selected_value = row["source_b_value"]
            flagged_source = row["source_a"]
            flagged_value = row["source_a_value"]
        else:
            selected_value = (
                "Les deux valeurs sont conservées avec leur indication."
            )
            flagged_source = ""
            flagged_value = ""

        verified.append(
            {
                **row,
                "verified": len(errors) == error_count_before,
                "selected_value": selected_value,
                "flagged_source": flagged_source,
                "flagged_value": flagged_value,
                "selected_priority": (
                    source_priority(row[f"source_{selected_source}"])
                    if selected_source in {"a", "b"}
                    else None
                ),
                "review_status": "ai_annotated_pending_pharmacist",
            }
        )

    return verified, errors


def build_report(path: Path = CURATED) -> dict[str, object]:
    conflicts, errors = validate_curated(path)
    return {
        "source": str(path.relative_to(ROOT)).replace("\\", "/"),
        "generated_on": date.today().isoformat(),
        "review_status": "ai_annotated_pending_pharmacist",
        "verification_errors": errors,
        "counts": {
            "total": len(conflicts),
            "verified": sum(
                1 for conflict in conflicts if conflict.get("verified")
            ),
            "same_scope_yes": sum(
                1 for conflict in conflicts if conflict["same_scope"] == "yes"
            ),
            "same_scope_partial": sum(
                1 for conflict in conflicts if conflict["same_scope"] == "partial"
            ),
            "same_scope_no": sum(
                1 for conflict in conflicts if conflict["same_scope"] == "no"
            ),
            "atc_code": sum(
                1 for conflict in conflicts if conflict["kind"] == "atc_code"
            ),
            "dose": sum(
                1
                for conflict in conflicts
                if conflict["kind"]
                in {"max_daily_dose", "product_scope", "intra_document_dose"}
            ),
            "pending_pharmacist_review": len(conflicts),
        },
        "conflicts": conflicts,
    }


def write_report(path: Path = REPORT) -> dict[str, object]:
    report = build_report()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return report


@lru_cache(maxsize=1)
def _brand_aliases() -> dict[str, str]:
    import pandas as pd

    if not NOMENCLATURE.is_file():
        return {}
    frame = pd.read_csv(NOMENCLATURE)
    aliases: dict[str, str] = {}
    for _, row in frame.iterrows():
        dci = norm_name(row.get("dci_nom_de_la_substance", ""))
        if not dci:
            continue
        aliases[dci] = dci
        for brand in str(row.get("brands", "")).split(","):
            normalized = norm_name(brand)
            if normalized:
                aliases[normalized] = dci
    return aliases


def format_conflict_notice(
    conflicts: Sequence[dict[str, object]],
    *,
    language: str = "fr",
) -> str:
    """Render verified disagreements with both exact passages and file names."""
    if not conflicts:
        return ""
    heading = (
        "Désaccords entre sources (annotation en attente de validation pharmacien)"
        if language == "fr"
        else "Source disagreements (pending pharmacist review)"
    )
    lines = [heading]
    for conflict in conflicts:
        selected = str(conflict["selected_source"])
        if selected in {"a", "b"}:
            retained_side = selected
            flagged_side = "b" if selected == "a" else "a"
            retained = (
                f"retenu : {conflict[f'source_{retained_side}']} — "
                f"« {conflict[f'source_{retained_side}_passage']} » "
                f"[{Path(str(conflict[f'source_{retained_side}_file'])).name}]"
            )
            flagged = (
                f"signalé : {conflict[f'source_{flagged_side}']} — "
                f"« {conflict[f'source_{flagged_side}_passage']} » "
                f"[{Path(str(conflict[f'source_{flagged_side}_file'])).name}]"
            )
            body = f"{retained} ; {flagged}"
        else:
            body = " ; ".join(
                f"conservé : {conflict[f'source_{side}']} — "
                f"« {conflict[f'source_{side}_passage']} » "
                f"[{Path(str(conflict[f'source_{side}_file'])).name}]"
                for side in ("a", "b")
            )
        lines.append(
            f"- {conflict['conflict_id']} ({conflict['dci']}) : {body}."
        )
    return "\n".join(lines)


def find_conflicts_for_question(
    question: str,
    conflicts: list[dict[str, object]] | None = None,
) -> list[dict[str, object]]:
    """Return annotated conflicts whose medicine is mentioned in the question."""
    if conflicts is None:
        conflicts, _ = validate_curated()
    normalized_question = f" {norm_name(question)} "
    if not normalized_question.strip():
        return []

    aliases = _brand_aliases()
    matches: list[tuple[dict[str, object], str]] = []
    for conflict in conflicts:
        dci = norm_name(conflict["dci"])
        candidates = {dci}
        # A bare first word ("cotrimoxazole") must find the combination entry,
        # unless that word is itself a complete DCI of another entry
        # ("paracetamol" must not trigger "paracetamol codeine").
        all_dcis = {norm_name(item["dci"]) for item in conflicts}
        first_word = dci.split()[0] if dci.split() else ""
        if (
            len(dci.split()) > 1
            and first_word
            and first_word not in all_dcis
        ):
            candidates.add(first_word)
        candidates.update(
            alias for alias, target in aliases.items() if target == dci
        )
        # Longest first so "paracetamol codeine" wins over "paracetamol".
        for alias in sorted(candidates, key=len, reverse=True):
            if alias and f" {alias} " in normalized_question:
                matches.append((conflict, alias))
                break

    # A question about "paracétamol + codéine" must not also match the plain
    # paracetamol annotations. Keep the longest alias when aliases overlap.
    matched_aliases = {alias for _, alias in matches}
    best: dict[str, dict[str, object]] = {}
    for conflict, alias in matches:
        if any(
            alias != other and alias in other for other in matched_aliases
        ):
            continue
        best[str(conflict["conflict_id"])] = conflict

    return sorted(best.values(), key=lambda item: str(item["conflict_id"]))
