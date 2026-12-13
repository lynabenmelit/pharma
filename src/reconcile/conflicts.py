"""Detect source and graph conflicts and document their resolution precedence."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
import re
import subprocess
import argparse
import sys
from collections.abc import Mapping

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.source_policy import source_priority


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


def _date_rank(row: Mapping[str, object]) -> int:
    value = str(row.get("published_on") or "").strip()
    if not value:
        return -1
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(
            f"published_on must be YYYY-MM-DD or blank: {value!r}"
        )
    try:
        return date.fromisoformat(value).toordinal()
    except ValueError as error:
        raise ValueError(f"Invalid published_on date: {value!r}") from error


def _verified_snapshot_sha256(
    row: Mapping[str, object],
    provenance_path: Path,
) -> str:
    expected = str(row.get("sha256") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        return ""

    text_path = Path(str(row.get("text_path") or "").replace("\\", "/"))
    if not text_path.is_absolute():
        root = (
            provenance_path.parent.parent
            if provenance_path.parent.name.casefold() == "data"
            else provenance_path.parent
        )
        text_path = root / text_path
    if not text_path.is_file():
        return ""

    digest = hashlib.sha256(text_path.read_bytes()).hexdigest()
    return expected if digest == expected else ""


def _read_version_index(path: Path) -> dict[str, list[dict[str, str]]]:
    versions: dict[str, list[dict[str, str]]] = defaultdict(list)
    if not path.is_file():
        return versions

    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            published_on = (row.get("published_on") or "").strip()
            _date_rank({"published_on": published_on})
            metadata = {
                "doc_id": (row.get("doc_id") or "").strip(),
                "source": (row.get("source") or "").strip(),
                "source_version": (row.get("source_version") or "").strip(),
                "published_on": published_on,
                "sha256": _verified_snapshot_sha256(row, path),
            }
            for field in ("text_path", "raw_path"):
                name = Path((row.get(field) or "").replace("\\", "/")).name
                if name:
                    versions[name.casefold()].append(metadata)
    return versions


def _version_for_source(
    row: dict[str, str],
    versions: dict[str, list[dict[str, str]]],
) -> dict[str, object]:
    source_file = (row.get("source_file") or "").strip()
    explicit = {
        "source_version": (row.get("source_version") or "").strip(),
        "published_on": (row.get("published_on") or "").strip(),
    }
    name = Path(source_file.replace("\\", "/")).name.casefold()
    candidates = versions.get(name, [])
    if any(explicit.values()):
        _date_rank({"published_on": explicit["published_on"]})
        matching = {
            candidate["sha256"]
            for candidate in candidates
            if candidate["source_version"] == explicit["source_version"]
            and candidate["published_on"] == explicit["published_on"]
            and candidate["sha256"]
        }
        return {
            **explicit,
            "snapshot_sha256": next(iter(matching)) if len(matching) == 1 else "",
            "version_status": "versioned",
            "version_candidates": [],
        }

    unique = {
        (
            candidate["source_version"],
            candidate["published_on"],
            candidate["sha256"],
        )
        for candidate in candidates
    }
    if len(unique) == 1:
        source_version, published_on, snapshot_sha256 = next(iter(unique))
        if source_version or published_on:
            version_status = "versioned"
        elif snapshot_sha256:
            version_status = "snapshot_only"
        else:
            version_status = "unversioned"
        return {
            "source_version": source_version,
            "published_on": published_on,
            "snapshot_sha256": snapshot_sha256,
            "version_status": version_status,
            "version_candidates": [],
        }
    if len(unique) > 1:
        return {
            "source_version": "",
            "published_on": "",
            "snapshot_sha256": "",
            "version_status": "ambiguous",
            "version_candidates": [
                {
                    "source_version": source_version,
                    "published_on": published_on,
                    "snapshot_sha256": snapshot_sha256,
                }
                for source_version, published_on, snapshot_sha256 in sorted(unique)
            ],
        }
    return {
        "source_version": "",
        "published_on": "",
        "snapshot_sha256": "",
        "version_status": "unversioned",
        "version_candidates": [],
    }


def _version_coverage(path: Path) -> dict[str, object]:
    if not path.is_file():
        return {
            "total_sources": 0,
            "sources_with_published_on": 0,
            "sources_with_source_version": 0,
            "unversioned_sources": 0,
            "sources_with_verified_snapshot_sha256": 0,
        }

    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        _date_rank({"published_on": (row.get("published_on") or "").strip()})
    published_count = sum(
        bool((row.get("published_on") or "").strip()) for row in rows
    )
    version_count = sum(
        bool((row.get("source_version") or "").strip()) for row in rows
    )
    snapshot_count = sum(
        bool(_verified_snapshot_sha256(row, path)) for row in rows
    )
    return {
        "total_sources": len(rows),
        "sources_with_published_on": published_count,
        "sources_with_source_version": version_count,
        "sources_with_verified_snapshot_sha256": snapshot_count,
        "unversioned_sources": sum(
            not (row.get("published_on") or "").strip()
            and not (row.get("source_version") or "").strip()
            for row in rows
        ),
    }


def detect_provenance_conflicts(path: Path = PROVENANCE) -> list[dict]:
    conflicts = []
    by_path: dict[str, list[dict[str, str]]] = defaultdict(list)

    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            _date_rank({"published_on": (row.get("published_on") or "").strip()})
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
        published_dates = sorted({
            (row.get("published_on") or "").strip()
            for row in rows
            if (row.get("published_on") or "").strip()
        })
        versions = sorted({
            (row.get("source_version") or "").strip()
            for row in rows
            if (row.get("source_version") or "").strip()
        })
        if (
            len(dates) > 1
            or len(hashes) > 1
            or len(sources) > 1
            or len(published_dates) > 1
            or len(versions) > 1
        ):
            conflicts.append({
                "kind": "duplicate_source_path",
                "text_path": text_path,
                "sources": sources,
                "collected_on": dates,
                "published_on": published_dates,
                "source_version": versions,
                "sha256": hashes,
                "evidence": [
                    {
                        "doc_id": row.get("doc_id", ""),
                        "source": row.get("source", ""),
                        "collected_on": row.get("collected_on", ""),
                        "published_on": row.get("published_on", ""),
                        "source_version": row.get("source_version", ""),
                        "sha256": row.get("sha256", ""),
                    }
                    for row in rows
                ],
                "resolution": (
                    "Compare verified publication/update dates and source-version "
                    "labels. collected_on is collection time only; when verified "
                    "version metadata is missing or ambiguous, retain the evidence "
                    "and require dated manual review."
                ),
            })
    return conflicts


def detect_triple_conflicts(
    path: Path = TRIPLES,
    provenance: Path = PROVENANCE,
) -> list[dict]:
    conflicts = []
    versions = _read_version_index(provenance)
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
            key=lambda row: (
                _source_rank(row),
                -_date_rank(_version_for_source(row, versions)),
                str(_version_for_source(row, versions)["source_version"]).casefold(),
                (row.get("source_file") or "").casefold(),
                (row.get("object") or "").casefold(),
            ),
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
                    **_version_for_source(row, versions),
                }
                for row in ranked
            ],
            "resolution": (
                "Prefer the source most authoritative for the fact, then the "
                "latest verified published_on date within that authority. Never "
                "rank by collected_on; require dated manual review when version "
                "metadata or scope is unclear."
            ),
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
            key=lambda row: (
                _source_rank(row),
                -_date_rank(_version_for_source(row, versions)),
                str(_version_for_source(row, versions)["source_version"]).casefold(),
                (row.get("source_file") or "").casefold(),
                (row.get("relation") or "").casefold(),
            ),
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
                    **_version_for_source(row, versions),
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
        evidence = []
        seen_evidence: set[tuple[str, str, str, str, str]] = set()
        for row in rows:
            version = _version_for_source(row, versions)
            item = (
                (row.get("source_file") or "").strip(),
                (row.get("passage") or "").strip(),
                str(version["source_version"]),
                str(version["published_on"]),
                str(version["snapshot_sha256"]),
            )
            if item in seen_evidence:
                continue
            seen_evidence.add(item)
            evidence.append({
                "source_file": item[0],
                "passage": item[1],
                "source_version": item[2],
                "published_on": item[3],
                "snapshot_sha256": item[4],
                "collected_on": row.get("collected_on", ""),
                "version_status": version["version_status"],
                "version_candidates": version["version_candidates"],
            })
        if len(evidence) <= 1:
            continue
        conflicts.append({
            "kind": "source_evidence_version_conflict",
            "subject": subject,
            "relation": relation,
            "object": object_name,
            "evidence": evidence,
            "resolution": (
                "Compare exact source passages and verified source-version "
                "metadata. collected_on is not a version date; replace the graph "
                "fact only after dated manual clinical review."
            ),
        })
    return conflicts


def _conflict_id(conflict: dict) -> str:
    identity = "|".join([
        str(conflict.get("kind", "")),
        str(conflict.get("candidate_id", "")),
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


def detect_documented_evidence_conflicts(provenance: Path = PROVENANCE) -> list[dict]:
    """Detect a bounded set of known cross-source conflicts from the local corpus."""
    candidates = [
        ("celecoxib_atc", "célécoxib", "has_atc", "M01AH01 vs L01XX33",
         "data/medicaments_clean.csv", "data/raw/dzairPharma/dzairPharma_célécoxib.pdf"),
        ("ketoprofen_daily_dose", "kétoprofène", "dose_max", "300 mg/j forum vs 200 mg notice",
         "tests/test_questions.json", "data/text/anpp/anpp_KETOPROFENE.txt"),
        ("flagyl_withdrawal", "metronidazole", "registration_status", "withdrawn product vs retained leaflet",
         "data/medicaments_clean.csv", "data/text/anpp/anpp_métronidazole.txt"),
        ("amoxicillin_dose", "amoxicilline", "dose", "international SPL vs Algerian RCP",
         "data/text/dailyMed/dailymed_amoxicilline.txt", "data/raw/anpp"),
        ("levofloxacin_dose", "lévofloxacine", "dose", "international SPL vs Algerian nomenclature",
         "data/text/dailyMed/dailyMed_lévofloxacine.txt", "data/medicaments_clean.csv"),
        ("diclofenac_dose", "diclofénac", "dose", "DailyMed doses vs ANPP product doses",
         "data/text/dailyMed/dailymed_diclofenac_carlsbad.txt", "data/text/anpp/anpp_diclofénac.txt"),
        ("bisoprolol_dose", "bisoprolol", "dose", "international SPL vs Algerian RCP",
         "data/text/dailyMed/dailyMed_bisoprolol_microlabs.txt", "data/text/anpp/anpp_cardensiel_bisoprolol_2-5mg.txt"),
        ("ibuprofen_dose", "ibuprofène", "dose", "DzairPharma 600 mg vs ANPP 400 mg product claims",
         "data/text/dzairPharma/dzairPharma_IBUPRANE.txt", "data/text/anpp/anpp_GELFEN_5_gel.txt"),
        ("piroxicam_form", "piroxicam", "form", "DzairPharma tablet vs ANPP suppository product",
         "data/text/dzairPharma/dzairPharma_piroxicam.txt", "data/text/anpp/anpp_piroxicam.txt"),
        ("paracetamol_dose", "paracétamol", "dose", "international SPL vs ANPP 1 g product",
         "data/text/dailyMed/dailymed_paracetamol.txt", "data/text/anpp/anpp_paracétamol_Panadol 1g.txt"),
    ]
    conflicts = []
    for conflict_id, subject, relation, description, *evidence_paths in candidates:
        evidence = []
        for evidence_path in evidence_paths:
            path = ROOT / evidence_path
            if path.is_file() or (evidence_path.endswith("/anpp") and (ROOT / evidence_path).is_dir()):
                evidence.append({"source_file": evidence_path})
        if len(evidence) < 2:
            continue
        conflicts.append({
            "kind": "documented_cross_source_conflict",
            "subject": subject,
            "relation": relation,
            "objects": [description],
            "evidence": evidence,
            "resolution": (
                "Prefer the source ranked highest for the specific fact and retain "
                "the exact evidence. Do not silently overwrite product scope or dose."
            ),
            "candidate_id": conflict_id,
        })
    return conflicts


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
        detect_triple_conflicts(triples)
        + detect_documented_evidence_conflicts(provenance),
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
            "When authority is equal, prefer the latest verified published_on date; source_version is an auditable label. collected_on records collection time only and never determines version precedence.",
            "When official version metadata is missing or ambiguous, do not infer a source version; retain the verified local snapshot hash and require dated manual review.",
            "Never silently overwrite a conflicting value; retain evidence and add a dated manual-review record.",
            "Keep raw and text snapshots immutable; changes to cleaned data require a new commit.",
        ],
        "version_metadata": _version_coverage(provenance),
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
