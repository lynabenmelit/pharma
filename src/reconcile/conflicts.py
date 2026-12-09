"""Detect source and graph conflicts and document their resolution precedence."""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
import subprocess
import argparse

from src.source_policy import source_priority


ROOT = Path(__file__).resolve().parents[2]
PROVENANCE = ROOT / "data" / "provenance.csv"
TRIPLES = ROOT / "data" / "graph" / "triples_merged.csv"
REPORT = ROOT / "reports" / "source_conflict_resolution.json"
REVIEWS = ROOT / "reports" / "source_conflict_reviews.csv"

SINGLE_VALUE_RELATIONS = {"has_atc", "brand_of"}
INTERACTION_PREFIX = "interacts_with:"


def _source_rank(row: dict[str, str]) -> int:
    source = row.get("source", "") or row.get("source_file", "")
    rank = source_priority(source)
    if rank != 99:
        return rank
    try:
        return int(row.get("authority_level", "") or 99)
    except ValueError:
        return 99


def _date_rank(row: dict[str, str]) -> int:
    value = (row.get("collected_on") or "").strip()
    try:
        return date.fromisoformat(value).toordinal()
    except ValueError:
        return -1


def detect_provenance_conflicts(path: Path = PROVENANCE) -> list[dict]:
    conflicts = []
    by_path: dict[str, list[dict[str, str]]] = defaultdict(list)

    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            text_path = (row.get("text_path") or "").strip()
            if text_path:
                by_path[text_path.replace("\\", "/")].append(row)

    for text_path, rows in sorted(by_path.items()):
        if len(rows) < 2:
            continue
        dates = sorted({
            (row.get("collected_on") or "").strip()
            for row in rows
            if (row.get("collected_on") or "").strip()
        })
        hashes = sorted({
            (row.get("sha256") or "").strip()
            for row in rows
            if (row.get("sha256") or "").strip()
        })
        sources = sorted({
            (row.get("source") or "").strip()
            for row in rows
            if (row.get("source") or "").strip()
        })
        if len(dates) > 1 or len(hashes) > 1 or len(sources) > 1:
            conflicts.append({
                "kind": "duplicate_source_path",
                "text_path": text_path,
                "sources": sources,
                "collected_on": dates,
                "sha256": hashes,
                "resolution": "Verify the source snapshot; keep the latest dated, identical snapshot and remove or flag duplicate metadata.",
            })
    return conflicts


def detect_triple_conflicts(path: Path = TRIPLES) -> list[dict]:
    conflicts = []
    by_fact: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    by_interaction: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)

    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            relation = (row.get("relation") or "").strip()
            subject = (row.get("subject") or "").strip()
            if relation in SINGLE_VALUE_RELATIONS:
                by_fact[(subject, relation)].append(row)
            if relation.startswith(INTERACTION_PREFIX):
                by_interaction[(subject, (row.get("object") or "").strip())].append(row)

    for (subject, relation), rows in sorted(by_fact.items()):
        objects = sorted({
            (row.get("object") or "").strip()
            for row in rows
            if (row.get("object") or "").strip()
        })
        if len(objects) <= 1:
            continue
        ranked = sorted(
            rows,
            key=lambda row: (_source_rank(row), -_date_rank(row)),
        )
        conflicts.append({
            "kind": "single_value_contradiction",
            "subject": subject,
            "relation": relation,
            "objects": objects,
            "evidence": [
                {
                    "object": row.get("object", ""),
                    "source_file": row.get("source_file", ""),
                    "authority_level": row.get("authority_level", ""),
                    "collected_on": row.get("collected_on", ""),
                }
                for row in ranked
            ],
            "resolution": "Prefer the source most authoritative for the fact; compare verified publication/update dates, not collected_on. Require manual review when versions or scope are unclear.",
        })

    for (subject, object_name), rows in sorted(by_interaction.items()):
        levels = sorted({
            (row.get("relation") or "").strip()
            for row in rows
            if (row.get("relation") or "").strip()
        })
        if len(levels) <= 1:
            continue
        ranked = sorted(
            rows,
            key=lambda row: (_source_rank(row), -_date_rank(row)),
        )
        conflicts.append({
            "kind": "interaction_level_contradiction",
            "subject": subject,
            "object": object_name,
            "relations": levels,
            "evidence": [
                {
                    "relation": row.get("relation", ""),
                    "source_file": row.get("source_file", ""),
                    "authority_level": row.get("authority_level", ""),
                    "collected_on": row.get("collected_on", ""),
                    "passage": row.get("passage", ""),
                }
                for row in ranked
            ],
            "resolution": "Use ANSM/official interaction classification precedence; require dated clinical review before changing any interaction level.",
        })

    by_evidence: dict[tuple[str, str, str], list[dict[str, str]]] = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            fact = (
                (row.get("subject") or "").strip(),
                (row.get("relation") or "").strip(),
                (row.get("object") or "").strip(),
            )
            by_evidence[fact].append(row)

    for (subject, relation, object_name), rows in sorted(by_evidence.items()):
        source_passages = sorted({
            (
                (row.get("source_file") or "").strip(),
                (row.get("passage") or "").strip(),
            )
            for row in rows
        })
        if len(source_passages) <= 1:
            continue
        conflicts.append({
            "kind": "source_evidence_version_conflict",
            "subject": subject,
            "relation": relation,
            "object": object_name,
            "evidence": [
                {
                    "source_file": source_file,
                    "passage": passage,
                }
                for source_file, passage in source_passages
            ],
            "resolution": "Compare the exact source passages and replace the graph fact only after manual clinical review.",
        })
    return conflicts


def _conflict_id(conflict: dict) -> str:
    identity = "|".join([
        str(conflict.get("kind", "")),
        str(conflict.get("text_path", conflict.get("subject", ""))),
        str(conflict.get("relation", "")),
        str(conflict.get("object", "")),
    ])
    import hashlib

    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]


def _git_metadata() -> dict[str, str | bool]:
    def git(*args: str) -> str:
        try:
            return subprocess.check_output(
                ["git", *args],
                cwd=ROOT,
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            return ""

    branch = git("branch", "--show-current")
    return {
        "branch": branch,
        "commit": git("rev-parse", "HEAD"),
        "dirty": bool(git("status", "--porcelain")),
        "allowed_for_updates": branch in {"", "main"},
    }


def load_reviews(path: Path = REVIEWS) -> dict[str, dict[str, str]]:
    if not path.is_file():
        return {}
    reviews = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            conflict_id = (row.get("conflict_id") or "").strip()
            reviewed_on = (row.get("reviewed_on") or "").strip()
            try:
                date.fromisoformat(reviewed_on)
            except ValueError:
                continue
            required = (
                "reviewer",
                "decision",
                "selected_evidence",
                "rationale",
            )
            if conflict_id and all((row.get(field) or "").strip() for field in required):
                reviews[conflict_id] = row
    return reviews


def apply_reviews(conflicts: list[dict], reviews: dict[str, dict[str, str]]) -> list[dict]:
    annotated = []
    for conflict in conflicts:
        item = dict(conflict)
        conflict_id = _conflict_id(conflict)
        review = reviews.get(conflict_id)
        item["conflict_id"] = conflict_id
        item["status"] = "resolved" if review else "pending_manual_review"
        item["review"] = review or None
        annotated.append(item)
    return annotated


def reconcile(
    provenance: Path = PROVENANCE,
    triples: Path = TRIPLES,
    reviews: Path = REVIEWS,
) -> dict:
    provenance_conflicts = apply_reviews(
        detect_provenance_conflicts(provenance),
        load_reviews(reviews),
    )
    triple_conflicts = apply_reviews(
        detect_triple_conflicts(triples),
        load_reviews(reviews),
    )
    all_conflicts = provenance_conflicts + triple_conflicts
    return {
        "git": _git_metadata(),
        "precedence": [
            "1. Nomenclature/official national medicine list for names, ATC and registered forms",
            "2. ANPP RCP product documents for product-specific contraindications and local updates",
            "3. ANSM/BDPM regulatory and nomenclature references",
            "4. DailyMed",
            "5. DzairPharma",
            "99. Unknown source: never authoritative by itself",
        ],
        "resolution_rules": [
            "Prefer a higher-ranked official source over a lower-ranked commercial or international source.",
            "When authority is equal, compare the verified publication/update date; collected_on records collection time and is not a substitute. Require manual review if the source version is unclear.",
            "Never silently overwrite a conflicting value; retain evidence and add a dated manual-review record.",
            "Keep raw and text snapshots immutable; changes to cleaned data require a new commit.",
        ],
        "provenance_conflicts": provenance_conflicts,
        "triple_conflicts": triple_conflicts,
        "counts": {
            "provenance_conflicts": len(provenance_conflicts),
            "triple_conflicts": len(triple_conflicts),
            "resolved": sum(
                1 for conflict in all_conflicts
                if conflict["status"] == "resolved"
            ),
            "pending_manual_review": sum(
                1 for conflict in all_conflicts
                if conflict["status"] == "pending_manual_review"
            ),
        },
    }


def init_review_template(
    provenance: Path = PROVENANCE,
    triples: Path = TRIPLES,
    output: Path = REVIEWS,
) -> int:
    result = reconcile(provenance, triples, output)
    conflicts = (
        result["provenance_conflicts"] + result["triple_conflicts"]
    )
    fieldnames = (
        "conflict_id",
        "reviewer",
        "reviewed_on",
        "decision",
        "selected_evidence",
        "rationale",
    )
    existing = load_reviews(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for conflict in conflicts:
            current = existing.get(conflict["conflict_id"], {})
            writer.writerow({
                "conflict_id": conflict["conflict_id"],
                "reviewer": current.get("reviewer", ""),
                "reviewed_on": current.get("reviewed_on", ""),
                "decision": current.get("decision", ""),
                "selected_evidence": current.get("selected_evidence", ""),
                "rationale": current.get("rationale", ""),
            })
    return len(conflicts)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--init-reviews",
        action="store_true",
        help="Create or refresh the dated manual conflict-review CSV.",
    )
    args = parser.parse_args()

    if args.init_reviews:
        count = init_review_template()
        print(f"Conflict review rows: {count}")
        print(f"Saved: {REVIEWS}")

    result = reconcile()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(
        json.dumps(result, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print(f"\nSaved: {REPORT}")


if __name__ == "__main__":
    main()
