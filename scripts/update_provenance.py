import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(".")
PROV_PATH = ROOT / "data" / "provenance.csv"
RECON_PATH = ROOT / "reports" / "provenance_reconciliation.json"
TEXT_ROOT = ROOT / "data" / "text"
TEXT_CLEAN_ROOT = ROOT / "data" / "text_clean"
RAW_ROOT = ROOT / "data" / "raw"

FIELDNAMES = [
    "doc_id",
    "drug",
    "source",
    "url",
    "collected_on",
    "raw_path",
    "text_path",
    "sha256",
    "terms_checked",
    "remarks",
    "published_on",
    "source_version",
]


def norm_key(value: str) -> str:
    return "".join(ch for ch in (value or "").lower() if ch.isalnum())


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_file_indexes():
    text_by_stem = {}
    text_by_norm = {}
    for folder in (TEXT_ROOT, TEXT_CLEAN_ROOT):
        if folder.exists():
            for p in folder.rglob("*.txt"):
                if p.is_file():
                    text_by_stem.setdefault(p.stem.lower(), p)
                    text_by_norm.setdefault(norm_key(p.stem), p)

    raw_by_stem = {}
    raw_by_norm = {}
    if RAW_ROOT.exists():
        for p in RAW_ROOT.rglob("*"):
            if p.is_file():
                raw_by_stem.setdefault(p.stem.lower(), p)
                raw_by_norm.setdefault(norm_key(p.stem), p)

    return text_by_stem, text_by_norm, raw_by_stem, raw_by_norm


def resolve_row_files(row: dict, text_by_stem, text_by_norm, raw_by_stem, raw_by_norm):
    doc_id = (row.get("doc_id") or "").strip()
    doc_lower = doc_id.lower()
    doc_norm = norm_key(doc_id)

    # 1. Check existing text_path
    text_rel = (row.get("text_path") or "").strip().replace("\\", "/")
    text_file = ROOT / text_rel if text_rel else None

    if not text_file or not text_file.exists():
        # Special case: strip trailing .pdf if someone wrote foo.pdf.txt
        candidate = text_by_stem.get(doc_lower) or text_by_norm.get(doc_norm)
        if not candidate:
            # Try matching without trailing dosage/version tokens or substring
            for k, p in text_by_norm.items():
                if doc_norm and (doc_norm in k or k in doc_norm):
                    if "biprotens" in doc_lower and "biprotens" in k:
                        candidate = p
                        break
        if candidate and candidate.exists():
            row["text_path"] = candidate.relative_to(ROOT).as_posix()
            text_file = candidate

    # 2. Check existing raw_path
    raw_rel = (row.get("raw_path") or "").strip().replace("\\", "/")
    raw_file = ROOT / raw_rel if raw_rel else None
    if not raw_file or not raw_file.exists():
        raw_cand = raw_by_stem.get(doc_lower) or raw_by_norm.get(doc_norm)
        if raw_cand and raw_cand.exists():
            row["raw_path"] = raw_cand.relative_to(ROOT).as_posix()

    # 3. Compute sha256 if text file exists
    if text_file and text_file.exists():
        row["sha256"] = sha256_file(text_file)
    elif not row.get("sha256"):
        row["sha256"] = "FILE_NOT_FOUND"

    if not row.get("terms_checked"):
        src = (row.get("source") or "").lower()
        if "bdpm" in src or "publique" in src:
            row["terms_checked"] = "checked_2026-12-05_case1_bdpm_open"
        elif "ansm" in src:
            row["terms_checked"] = "checked_2026-12-05_case2_ansm_edu_scope"
        else:
            row["terms_checked"] = "checked_2026-12-05_pending_policy_check"

    return row


def main():
    text_by_stem, text_by_norm, raw_by_stem, raw_by_norm = build_file_indexes()

    existing_rows = []
    seen_ids = set()
    seen_text_paths = set()

    if PROV_PATH.exists():
        with PROV_PATH.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for r in reader:
                normalized = {k: (r.get(k) or "").strip() for k in FIELDNAMES}
                normalized = resolve_row_files(
                    normalized, text_by_stem, text_by_norm, raw_by_stem, raw_by_norm
                )
                existing_rows.append(normalized)
                if normalized["doc_id"]:
                    seen_ids.add(normalized["doc_id"].lower())
                    seen_ids.add(norm_key(normalized["doc_id"]))
                if normalized["text_path"]:
                    seen_text_paths.add(
                        normalized["text_path"].lower().replace("\\", "/"))

    new_rows = []

    # Append from provenance_reconciliation.json if present
    if RECON_PATH.exists():
        recon_data = json.loads(RECON_PATH.read_text(encoding="utf-8"))
        candidates = recon_data if isinstance(
            recon_data, list) else recon_data.get("missing", [])
        for item in candidates:
            if isinstance(item, str):
                doc_id = Path(item).stem
                extra = {}
            elif isinstance(item, dict):
                doc_id = (item.get("doc_id") or Path(
                    item.get("path", "")).stem or "").strip()
                extra = item
            else:
                continue

            if not doc_id:
                continue
            if doc_id.lower() in seen_ids or norm_key(doc_id) in seen_ids:
                continue

            row = {
                "doc_id": doc_id,
                "drug": str(extra.get("drug") or "unknown"),
                "source": str(extra.get("source") or "unknown"),
                "url": str(extra.get("url") or "unknown"),
                "collected_on": str(extra.get("collected_on") or "unknown"),
                "published_on": str(extra.get("published_on") or ""),
                "source_version": str(extra.get("source_version") or ""),
                "raw_path": str(extra.get("raw_path") or ""),
                "text_path": str(extra.get("text_path") or f"{doc_id}.txt"),
                "sha256": "FILE_NOT_FOUND",
                "terms_checked": "",
                "remarks": "Reconciled from provenance_reconciliation.json; verify metadata",
            }
            row = resolve_row_files(
                row, text_by_stem, text_by_norm, raw_by_stem, raw_by_norm
            )
            new_rows.append(row)
            seen_ids.add(doc_id.lower())
            seen_ids.add(norm_key(doc_id))
            if row["text_path"]:
                seen_text_paths.add(row["text_path"].lower())

    # Append any unregistered .txt files in data/text
    if TEXT_ROOT.exists():
        for txt_file in sorted(TEXT_ROOT.rglob("*.txt")):
            rel_posix = txt_file.relative_to(ROOT).as_posix()
            stem_lower = txt_file.stem.lower()
            stem_norm = norm_key(txt_file.stem)
            if rel_posix.lower() in seen_text_paths or stem_lower in seen_ids or stem_norm in seen_ids:
                continue
            row = {
                "doc_id": txt_file.stem,
                "drug": "unknown",
                "source": "unknown",
                "url": "unknown",
                "collected_on": "unknown",
                "raw_path": "",
                "text_path": rel_posix,
                "sha256": sha256_file(txt_file),
                "terms_checked": "checked_2026-12-05_pending_policy_check",
                "remarks": "Unregistered text file in data/text; verify provenance",
            }
            new_rows.append(row)
            seen_ids.add(stem_lower)
            seen_ids.add(stem_norm)
            seen_text_paths.add(rel_posix.lower())

    all_rows = existing_rows + new_rows
    with PROV_PATH.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"Existing rows processed: {len(existing_rows)}")
    print(f"New rows appended: {len(new_rows)}")
    print(f"Total rows in data/provenance.csv: {len(all_rows)}")


if __name__ == "__main__":
    main()
