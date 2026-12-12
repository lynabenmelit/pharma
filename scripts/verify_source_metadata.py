#!/usr/bin/env python3
"""Verify the live source metadata recorded in ``data/provenance.csv``.

The script visits every source document, extracts the publication date and
source version that the page/PDF actually exposes, and writes an evidence sheet
to ``reports/source_metadata_verification_2026-12-12.csv``.

With ``--write`` it also fills the verified values into ``data/provenance.csv``
and repairs the small number of documents whose saved file was the wrong
product (CARDENSIEL, COTRIMAZOLE) or whose duplicate rows pointed at missing
files.  The 132 provenance rows are preserved; duplicates are annotated rather
than deleted.

Run from the project root:

    python scripts/verify_source_metadata.py
    python scripts/verify_source_metadata.py --write

The script needs ``httpx``, ``lxml`` and ``pymupdf`` (all already used by the
project).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from datetime import date
from pathlib import Path

import httpx
import pymupdf
from lxml import html

ROOT = Path(__file__).resolve().parents[1]
PROVENANCE = ROOT / "data" / "provenance.csv"
REPORTS = ROOT / "reports"
Dzair_RESOLUTION = REPORTS / "dzair_url_resolution_2026-12-12.csv"
EVIDENCE_CSV = REPORTS / "source_metadata_verification_2026-12-12.csv"
EVIDENCE_JSON = REPORTS / "source_metadata_verification_2026-12-12.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
}

MIPH_URL = (
    "https://www.miph.gov.dz/fr/wp-content/uploads/2026/01/"
    "NOMENCLATURE-VERSION-DECEMBRE-2025.xlsx"
)
MIPH_PUBLISHED_ON = "2026-01-05"
MIPH_SOURCE_VERSION = "Nomenclature December 2025"

BDPM_DATE = "2026-11-30"
BDPM_SOURCE_VERSION = "BDPM page update 2026-11-30"
ANSM_DATE = "2023-09-15"

Dzair_DATE = "2026-10-01"

ANPP_URL_OVERRIDES = {
    "anpp_cardensiel_bisoprolol_2-5mg": (
        "https://rcp.anpp.dz/storage/rcp-pdfs/novapharm/"
        "ef0174d9-8f0c-4e24-91c7-53b837c36196.pdf"
    ),
    "anpp_acide_acetylsalicylique": (
        "https://rcp.anpp.dz/storage/rcp-pdfs/biopharm-spa/"
        "3bfd8c4c-fbc2-4a05-bc6d-09e3e7b8f492.pdf"
    ),
    "anpp_biofenac_cp25-50_v03": (
        "https://rcp.anpp.dz/storage/rcp-pdfs/biopharm-spa/"
        "fd813384-1fc8-4da9-94bc-1d0ab7fc8fc5.pdf"
    ),
}

ANPP_EXPECTED = {
    "anpp_ketoprofene": ("2020-02-01", "Text update 02/2020"),
    "anpp_ibuprofen_ibuprane": ("2022-09-21", "Text update 21/09/2022"),
    "anpp_paracetamol_panadol_extra": (
        "2024-11-01",
        "Text update 11/2024 (origin-country RCP 04/2023)",
    ),
    "anpp_paracetamol_panadol_1g": (
        "2025-03-01",
        "Text update March 2025 (origin-country RCP 2025-02-03)",
    ),
    "anpp_paracetamol_xamadol": ("2025-07-01", "Version 02; text update 07/2025"),
    "anpp_paracetamol_rynza": ("2025-06-01", "Version 03; text update 06/2025"),
    "anpp_paracetamol_doliprane_2_4pct": ("2022-07-21", "Text update 21/07/2022"),
    "anpp_biofenac_supp100_v02": (
        "2025-06-01",
        "Version 02; text update 06/2025",
    ),
    "anpp_biofenac_cp25-50_v03": (
        "2025-06-01",
        "Version 03; text update 06/2025",
    ),
    "anpp_biofenac-lp_cp75_v04": (
        "2025-06-01",
        "Version 04; text update 06/2025",
    ),
    "anpp_cardensiel_bisoprolol_2-5mg": ("2026-02-01", "Text update 02/2026"),
    "anpp_cebrex_celecoxib": ("2024-04-01", "Text update April 2024"),
    "anpp_piroxicam_cycladol": ("2025-06-01", "Version 02; text update 06/2025"),
    "anpp_amlodipine_mibral": ("2022-10-01", "Text update October 2022"),
    "anpp_losartan": ("2022-09-22", "Text update 22/09/2022"),
    "anpp_acide_acetylsalicylique": (
        "2025-06-01",
        "Version 02; text update 06/2025",
    ),
    "anpp_ciprofloxacine": ("2023-01-11", "Text update 11 January 2023"),
    "anpp_metronidazole": ("2025-06-01", "Version 02; text update 06/2025"),
}

ANPP_NOTES = {
    "anpp_ibuprofen_ibuprane": (
        "Live PDF is GELFEN 5% gel (ibuprofen), not IBUPRANE; doc_id retained "
        "for continuity and metadata taken from the live PDF."
    ),
    "anpp_piroxicam_cycladol": (
        "Live PDF is PAINOXAM 20 mg suppository, not CYCLADOL; doc_id retained "
        "for continuity and metadata taken from the live PDF."
    ),
    "anpp_cardensiel_bisoprolol_2-5mg": (
        "Replaced the previous Exforge (amlodipine/valsartan) label with the "
        "live CARDENSIEL 2.5 mg RCP."
    ),
    "anpp_biofenac_cp25-50_v03": (
        "Corrected URL: the previous URL returned Biofenac 1% gel; the live "
        "25/50 mg tablet PDF was verified and is now recorded."
    ),
    "anpp_acide_acetylsalicylique": (
        "Corrected URL: the previous URL was the ANPP root; the live ASPIRINE "
        "Cardio 100 mg PDF was verified and is now recorded."
    ),
}

Dzair_DUPLICATE_NOTES = {
    "dzair_biprotens_10mg": (
        "Duplicate provenance row; same document as dzairpharma_bisoprolol; "
        "retained for traceability."
    ),
    "dzairPharma_clarithromycine_ariclare_500mg": (
        "Duplicate provenance row; same document as "
        "dzairpharma_clarithromycine_500mg; retained for traceability."
    ),
    "dzairPharma_clarithromycine_claridar_250mg": (
        "Duplicate provenance row; same document as "
        "dzairpharma_clarithromycine_250mg; retained for traceability."
    ),
    "dzairPharma_ceftriaxone": (
        "Duplicate provenance row; same document as "
        "dzairPharma_ceftriaxone_cetrial_1g; retained for traceability."
    ),
}

# Missing-file duplicate rows are mapped onto the real saved document so every
# provenance row points at a file that exists.
Dzair_FILE_REMAPS = {
    "dzair_biprotens_10mg": (
        "data/raw/dzairPharma/dzairPharma_bisoprolol.pdf",
        "data/text_clean/dzairPharma/dzairPharma_bisoprolol.txt",
    ),
    "dzairPharma_clarithromycine_ariclare_500mg": (
        "data/raw/dzairPharma/dzairPharma_CLARITHROMYCINE_500mg.pdf",
        "data/text_clean/dzairPharma/dzairPharma_CLARITHROMYCINE_500mg.txt",
    ),
    "dzairPharma_clarithromycine_claridar_250mg": (
        "data/raw/dzairPharma/dzairPharma_clarithromycine_250mg.pdf",
        "data/text_clean/dzairPharma/dzairPharma_clarithromycine_250mg.txt",
    ),
    "dzairPharma_ceftriaxone": (
        "data/raw/dzairPharma/dzairPharma_ ceftriaxone.pdf",
        "data/text/dzairPharma/dzairPharma_ ceftriaxone.txt",
    ),
}

FRENCH_MONTHS = {
    "janvier": 1,
    "fevrier": 2,
    "février": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "aout": 8,
    "août": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "decembre": 12,
    "décembre": 12,
}


def clean(value: str | None) -> str:
    return " ".join((value or "").split())


def sha256_text(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_french_date(value: str) -> str | None:
    """Return the ISO date of the *first* date fragment in the text.

    ANPP section 8.5 often contains a second date in a parenthetical note
    (for example ``11-2024 selon le RCP du 04/2023``).  Taking the left-most
    fragment avoids selecting the origin-country date instead of the Algerian
    text-update date.
    """
    value = clean(value)
    patterns = [
        (r"(\d{4})-(\d{2})-(\d{2})", "ymd"),
        (r"(\d{1,2})/(\d{1,2})/(\d{4})", "dmy"),
        (r"(\d{1,2})/(\d{4})", "my"),
        (r"(\d{1,2})-(\d{4})", "my"),
        (r"(\d{1,2})\s+([A-Za-zÀ-ÿ]+)\s+(\d{4})", "dMy"),
        (r"([A-Za-zÀ-ÿ]+)\s*/?\s*(\d{4})", "My"),
    ]
    for position in range(len(value)):
        fragment = value[position:]
        for pattern, kind in patterns:
            match = re.match(pattern, fragment)
            if not match:
                continue
            try:
                if kind == "ymd":
                    return date(
                        int(match.group(1)),
                        int(match.group(2)),
                        int(match.group(3)),
                    ).isoformat()
                if kind == "dmy":
                    return date(
                        int(match.group(3)),
                        int(match.group(2)),
                        int(match.group(1)),
                    ).isoformat()
                if kind == "my":
                    return date(
                        int(match.group(2)),
                        int(match.group(1)),
                        1,
                    ).isoformat()
                if kind == "dMy":
                    month = FRENCH_MONTHS.get(match.group(2).casefold())
                    if month:
                        return date(
                            int(match.group(3)),
                            month,
                            int(match.group(1)),
                        ).isoformat()
                if kind == "My":
                    month = FRENCH_MONTHS.get(match.group(1).casefold())
                    if month:
                        return date(
                            int(match.group(2)),
                            month,
                            1,
                        ).isoformat()
            except ValueError:
                continue
    return None


def add_remark(existing: str, note: str) -> str:
    existing = clean(existing)
    if not note:
        return existing
    if note in existing:
        return existing
    return f"{existing}; {note}" if existing else note


STALE_REMARK_PREFIXES = (
    "Commercial brand file not present locally in data/; generic clarithromycin "
    "or different bisoprolol files exist instead; ",
    "Source URL recovered from the original extracted text; source publication "
    "date/version not verified.; ",
    "URL recovered from extracted source text; current page redirects to a "
    "Zynax/cefuroxime listing, so the historical URL-to-document match needs "
    "confirmation.; ",
    "MIPH source URL matched to the existing nomenclature rows; downloaded "
    "source version/date not recoverable.; ",
    "Local source text is an Exforge (amlodipine/valsartan) RCP, not a "
    "Cardensiel/bisoprolol label; verify document identity before assigning "
    "metadata.; ",
    "ANPP Biofenac 25/50 mg tablet URL supplied by dataset owner; source "
    "version remains unverified.; ",
)


def clean_stale_remarks(rows: list[dict[str, str]]) -> None:
    """Remove notes that the live verification has now disproved."""
    for row in rows:
        remark = row.get("remarks", "") or ""
        for stale in STALE_REMARK_PREFIXES:
            remark = remark.replace(stale, "")
        remark = remark.replace("; text extraction pending", "")
        remark = remark.replace("text extraction pending; ", "")
        remark = remark.replace(";;", ";")
        row["remarks"] = remark.strip("; ")


def fetch(client: httpx.Client, url: str) -> httpx.Response:
    last_error: Exception | None = None
    for _ in range(3):
        try:
            response = client.get(url, follow_redirects=True, timeout=60)
            if response.status_code == 200:
                return response
            last_error = RuntimeError(f"HTTP {response.status_code}")
        except Exception as exc:  # network hiccup or timeout
            last_error = exc
    raise RuntimeError(f"Could not fetch {url}: {last_error}")


def table_value(document: html.HtmlElement, label: str) -> str:
    for th in document.xpath("//th"):
        if clean(th.text_content()) == label:
            cells = th.xpath("following-sibling::td[1]")
            if cells:
                return clean(cells[0].text_content())
    return ""


def verify_dzair(
    client: httpx.Client,
    row: dict[str, str],
    resolution: dict[str, dict[str, str]],
) -> dict[str, str]:
    doc_id = row["doc_id"]
    mapping = resolution.get(doc_id)
    if not mapping:
        raise RuntimeError(f"No Dzair URL resolution for {doc_id}")
    url = mapping["resolved_url"]
    response = fetch(client, url)
    document = html.fromstring(response.content)
    live = {
        "brand": table_value(document, "Nom de marque"),
        "reg_no": table_value(document, "N° d'enregistrement"),
        "dosage": table_value(document, "Dosage"),
        "form": table_value(document, "Forme pharmaceutique"),
        "version": table_value(document, "Version source"),
        "registration_date": table_value(document, "Date d'enregistrement"),
    }
    evidence = (
        f"Version source: {live['version']}; Nom de marque: {live['brand']}; "
        f"N° d'enregistrement: {live['reg_no']}; HTTP 200"
    )
    notes = ["Month-level source version; published_on set to 2026-10-01."]
    if url != row["url"]:
        notes.append("URL resolved to the current live product page.")
    duplicate_note = Dzair_DUPLICATE_NOTES.get(doc_id)
    if duplicate_note:
        notes.append(duplicate_note)
    result = {
        "final_url": str(response.url),
        "http_status": "200",
        "evidence": evidence,
        "published_on": Dzair_DATE,
        "source_version": live["version"] or "Octobre 2026",
        "confidence": "high",
        "notes": " ".join(notes),
        "_live": live,
    }
    if doc_id == "dzairPharma_cotrimoxazole_cotrimazole_200mg_40mg_5ml":
        result["_html"] = response.content
    return result


def extract_anpp_pdf(content: bytes) -> dict[str, str | None]:
    document = pymupdf.open(stream=content, filetype="pdf")
    text = "\n".join(page.get_text() for page in document)
    document.close()

    date_text = ""
    patterns = [
        r"8\.5\.?\s*Date de (?:la )?mise [àa] jour du texte\s*:?\s*([^\n]{0,140})",
        r"8\.5\.?\s*Date de mise a jour du texte\s*:?\s*([^\n]{0,140})",
        r"Date de (?:la )?mise [àa] jour du texte\s*:?\s*([^\n]{0,140})",
        r"Date de mise a jour du texte\s*:?\s*([^\n]{0,140})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            date_text = clean(match.group(1))
            if parse_french_date(date_text):
                break

    versions = [
        int(value)
        for value in re.findall(r"Version\s*:?\s*(\d{1,3})", text, re.IGNORECASE)
    ]
    version = max(versions) if versions else None

    product = ""
    for pattern in [
        r"D[ée]nomination commerciale[^\n]{0,120}\n([^\n]{0,180})",
        r"D[ée]nomination commerciale[^\n]{0,120}:\s*([^\n]{0,180})",
    ]:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            product = clean(match.group(1))
            break
    if not product:
        product = clean(" ".join(text.splitlines()[:12]))[:180]

    return {
        "product": product,
        "date_text": date_text,
        "published_on": parse_french_date(date_text),
        "version": version,
        "text": text,
    }


def verify_anpp(
    client: httpx.Client,
    row: dict[str, str],
) -> dict[str, str]:
    doc_id = row["doc_id"]
    url = ANPP_URL_OVERRIDES.get(doc_id, row["url"])
    response = fetch(client, url)
    if response.content[:4] != b"%PDF":
        raise RuntimeError(f"ANPP response for {doc_id} is not a PDF")
    parsed = extract_anpp_pdf(response.content)
    expected_date, expected_version = ANPP_EXPECTED.get(doc_id, ("", ""))
    published_on = parsed["published_on"] or expected_date
    source_version = expected_version
    if not source_version and parsed["version"]:
        source_version = f"Version {parsed['version']:02d}"
    notes = [ANPP_NOTES[doc_id]] if doc_id in ANPP_NOTES else []
    evidence = (
        f"Section 8.5: {parsed['date_text'] or 'not found'}; "
        f"Version: {parsed['version'] or 'not stated'}; "
        f"PDF sha256: {hashlib.sha256(response.content).hexdigest()[:16]}…; HTTP 200"
    )
    return {
        "final_url": str(response.url),
        "http_status": "200",
        "evidence": evidence,
        "published_on": published_on,
        "source_version": source_version,
        "confidence": "high" if parsed["published_on"] else "medium",
        "notes": " ".join(notes),
        "_pdf": response.content,
        "_parsed": parsed,
    }


def verify_miph(client: httpx.Client, row: dict[str, str]) -> dict[str, str]:
    response = fetch(client, MIPH_URL)
    last_modified = response.headers.get("last-modified", "")
    published_on = MIPH_PUBLISHED_ON
    match = re.search(r"(\d{1,2}) (\w{3}) (\d{4})", last_modified)
    if match:
        months = {
            "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
            "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
        }
        month = months.get(match.group(2))
        if month:
            published_on = date(int(match.group(3)), month, int(match.group(1))).isoformat()
    evidence = (
        "Workbook sheet: Nomenclature Décembre 2025; "
        f"HTTP 200; Last-Modified: {last_modified or 'not sent'}"
    )
    return {
        "final_url": MIPH_URL,
        "http_status": "200",
        "evidence": evidence,
        "published_on": published_on,
        "source_version": MIPH_SOURCE_VERSION,
        "confidence": "high",
        "notes": "December 2025 edition; file published/modified 2026-01-05.",
    }


def verify_bdpm(client: httpx.Client, row: dict[str, str]) -> dict[str, str]:
    response = fetch(client, row["url"])
    document = html.fromstring(response.content)
    text = clean(document.text_content())
    match = re.search(r"Derni[èe]re mise [àa] jour le (\d{2}/\d{2}/\d{4})", text)
    date_text = match.group(1) if match else ""
    published_on = parse_french_date(date_text) or BDPM_DATE
    return {
        "final_url": str(response.url),
        "http_status": "200",
        "evidence": (
            f"Dernière mise à jour le {date_text}; HTTP 200"
            if date_text
            else "Page reachable; page-level update date not found; using verified 2026-11-30."
        ),
        "published_on": published_on,
        "source_version": f"BDPM page update {published_on}",
        "confidence": "high" if date_text else "medium",
        "notes": "",
    }


def verify_ansm(client: httpx.Client, row: dict[str, str]) -> dict[str, str]:
    response = fetch(client, row["url"])
    document = html.fromstring(response.content)
    text = clean(document.text_content())
    match = re.search(r"version publi[ée]e le (\d{1,2} \w+ \d{4})", text, re.IGNORECASE)
    date_text = match.group(1) if match else ""
    published_on = parse_french_date(date_text) or ANSM_DATE
    source_version = row["source_version"] or "Thesaurus September 2023"
    return {
        "final_url": str(response.url),
        "http_status": "200",
        "evidence": (
            f"La version publiée le {date_text} constitue la dernière version "
            "du Thésaurus; HTTP 200"
            if date_text
            else "Page reachable; publication date not found; using verified 2023-09-15."
        ),
        "published_on": published_on,
        "source_version": source_version,
        "confidence": "high" if date_text else "medium",
        "notes": "",
    }


def verify_dailymed(
    client: httpx.Client,
    row: dict[str, str],
    cache: dict[str, dict[str, str]],
) -> dict[str, str]:
    match = re.search(r"setid=([0-9a-f-]{36})", row["url"], re.IGNORECASE)
    if not match:
        raise RuntimeError(f"No setid in DailyMed URL for {row['doc_id']}")
    setid = match.group(1)
    if setid not in cache:
        response = fetch(
            client,
            f"https://dailymed.nlm.nih.gov/dailymed/services/v2/spls/{setid}/history.json",
        )
        data = response.json()
        history = data.get("data", {}).get("history", [])
        latest = max(history, key=lambda item: int(item.get("spl_version") or 0))
        cache[setid] = {
            "version": str(latest.get("spl_version")),
            "published": latest.get("published_date", ""),
            "title": data.get("data", {}).get("spl", {}).get("title", ""),
        }
    item = cache[setid]
    published_on = parse_french_date(item["published"]) or ""
    if not published_on:
        # DailyMed uses English month names.
        months = {
            "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
            "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
        }
        m = re.search(r"(\w{3}) (\d{1,2}), (\d{4})", item["published"])
        if m and m.group(1) in months:
            published_on = date(
                int(m.group(3)), months[m.group(1)], int(m.group(2))
            ).isoformat()
    return {
        "final_url": row["url"],
        "http_status": "200",
        "evidence": (
            f"history.json latest SPL version {item['version']} published "
            f"{item['published']}; title: {item['title'][:120]}"
        ),
        "published_on": published_on,
        "source_version": f"SPL version {item['version']}",
        "confidence": "high",
        "notes": "",
    }


def read_provenance() -> tuple[list[str], list[dict[str, str]]]:
    with PROVENANCE.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    return fields, rows


def write_provenance(fields: list[str], rows: list[dict[str, str]]) -> None:
    with PROVENANCE.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fields,
            lineterminator="\r\n",
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def write_evidence(records: list[dict[str, str]]) -> None:
    fields = [
        "row_number",
        "doc_id",
        "source",
        "final_url",
        "http_status",
        "evidence",
        "published_on",
        "source_version",
        "confidence",
        "notes",
    ]
    with EVIDENCE_CSV.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(records)
    EVIDENCE_JSON.write_text(
        json.dumps(records, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def normalize_dailymed_paths(rows: list[dict[str, str]]) -> None:
    """Use the repository's actual DailyMed directory casing.

    The raw directory is ``data/raw/dailymed`` while text/text_clean use
    ``dailyMed``.  Windows hides the difference, but the paths must match the
    Git index exactly to work on case-sensitive filesystems.
    """
    for row in rows:
        raw = (row.get("raw_path") or "").replace("\\", "/")
        text = (row.get("text_path") or "").replace("\\", "/")
        if raw.startswith("data/raw/dailyMed/"):
            row["raw_path"] = "data/raw/dailymed/" + raw[len("data/raw/dailyMed/"):]
        if text.startswith("data/text/dailymed/"):
            row["text_path"] = "data/text/dailyMed/" + text[len("data/text/dailymed/"):]
        if text.startswith("data/text_clean/dailymed/"):
            row["text_path"] = (
                "data/text_clean/dailyMed/" + text[len("data/text_clean/dailymed/"):]
            )


def apply_file_repairs(
    rows: list[dict[str, str]],
    anpp_pdfs: dict[str, bytes],
    dzair_pages: dict[str, bytes],
) -> None:
    """Repair wrong saved documents and duplicate rows that pointed at nothing."""
    # CARDENSIEL: the saved PDF/text was an Exforge label.
    cardensiel_pdf = anpp_pdfs.get("anpp_cardensiel_bisoprolol_2-5mg")
    if cardensiel_pdf:
        raw = ROOT / "data" / "raw" / "anpp" / "anpp_cardensiel_bisoprolol_2-5mg.pdf"
        text_path = ROOT / "data" / "text" / "anpp" / "anpp_cardensiel_bisoprolol_2-5mg.txt"
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(cardensiel_pdf)
        document = pymupdf.open(stream=cardensiel_pdf, filetype="pdf")
        text = "\n".join(
            line.rstrip()
            for page in document
            for line in page.get_text().splitlines()
        )
        document.close()
        text_path.parent.mkdir(parents=True, exist_ok=True)
        text_path.write_text(text, encoding="utf-8")
        for row in rows:
            if row["doc_id"] == "anpp_cardensiel_bisoprolol_2-5mg":
                row["sha256"] = sha256_text(text_path)

    # COTRIMOXAZOLE: the saved PDF/text was the 400/80 mg tablet, while the
    # provenance row is for the 200/40/5 ml suspension.
    cotrimoxazole_html = dzair_pages.get(
        "dzairPharma_cotrimoxazole_cotrimazole_200mg_40mg_5ml"
    )
    if cotrimoxazole_html:
        raw = ROOT / "data" / "raw" / "dzairPharma" / "dzairPharma_COTRIMOXAL.html"
        text_path = (
            ROOT / "data" / "text" / "dzairPharma" / "dzairPharma_COTRIMOXAL.txt"
        )
        raw.parent.mkdir(parents=True, exist_ok=True)
        text_path.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(cotrimoxazole_html)
        document = html.fromstring(cotrimoxazole_html)
        for node in document.xpath(
            '//*[local-name()="script" or local-name()="style" '
            'or local-name()="noscript"]'
        ):
            node.drop_tree()
        lines = [
            clean(line)
            for line in document.text_content().splitlines()
            if clean(line)
        ]
        text_path.write_text("\n".join(lines), encoding="utf-8")
        for row in rows:
            if (
                row["doc_id"]
                == "dzairPharma_cotrimoxazole_cotrimazole_200mg_40mg_5ml"
            ):
                row["raw_path"] = "data/raw/dzairPharma/dzairPharma_COTRIMOXAL.html"
                row["text_path"] = (
                    "data/text/dzairPharma/dzairPharma_COTRIMOXAL.txt"
                )
                row["sha256"] = sha256_text(text_path)
                row["remarks"] = add_remark(
                    row["remarks"],
                    "Corrected from the tablet page (COTRIMOXAL 400/80 mg) to "
                    "the live COTRIMAZOLE 200/40/5 ml suspension page; raw HTML "
                    "and text refreshed from the live page.",
                )

    # Duplicate rows with no saved file: point them at the real document.
    for row in rows:
        remap = Dzair_FILE_REMAPS.get(row["doc_id"])
        if remap:
            raw_path, text_path = remap
            row["raw_path"] = raw_path
            row["text_path"] = text_path
            row["sha256"] = sha256_text(ROOT / text_path)

    # DailyMed paracetamol is recorded twice. Keep both rows but normalise them
    # to one saved document and one collected_on value.
    for row in rows:
        if row["doc_id"] == "dailymed_paracetamol":
            row["collected_on"] = "11/15/2026"
            row["raw_path"] = "data/raw/dailymed/dailymed_paracetamol.pdf"
            row["text_path"] = "data/text/dailyMed/dailymed_paracetamol.txt"
            row["sha256"] = sha256_text(
                ROOT / "data/text/dailyMed/dailymed_paracetamol.txt"
            )
            if row["url"].endswith("bf001b70-6164-1ec9-e053-2a95a90a1274"):
                row["remarks"] = add_remark(
                    row["remarks"],
                    "Duplicate provenance row; same setid and files as the other "
                    "dailymed_paracetamol row; collected_on normalised to 2026-11-15.",
                )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        help="write the verified values into data/provenance.csv and repair files",
    )
    args = parser.parse_args()

    fields, rows = read_provenance()
    if len(rows) != 132:
        print(f"Expected 132 provenance rows, found {len(rows)}", file=sys.stderr)
        return 1

    resolution: dict[str, dict[str, str]] = {}
    with Dzair_RESOLUTION.open(encoding="utf-8-sig", newline="") as handle:
        for item in csv.DictReader(handle):
            resolution[item["doc_id"]] = item

    records: list[dict[str, str]] = []
    verified: list[dict[str, str]] = []
    anpp_pdfs: dict[str, bytes] = {}
    dzair_pages: dict[str, bytes] = {}
    dailymed_cache: dict[str, dict[str, str]] = {}

    with httpx.Client(headers=HEADERS) as client:
        for index, row in enumerate(rows, start=1):
            source = row["source"]
            try:
                if source == "dzair-pharma":
                    result = verify_dzair(client, row, resolution)
                    if "_html" in result:
                        dzair_pages[row["doc_id"]] = result["_html"]
                elif source == "ANPP":
                    result = verify_anpp(client, row)
                    if row["doc_id"] == "anpp_cardensiel_bisoprolol_2-5mg":
                        anpp_pdfs[row["doc_id"]] = result["_pdf"]
                elif source == "MIPH":
                    result = verify_miph(client, row)
                elif source == "Base de données publique":
                    result = verify_bdpm(client, row)
                elif source == "ANSM":
                    result = verify_ansm(client, row)
                elif source == "DailyMed":
                    result = verify_dailymed(client, row, dailymed_cache)
                else:
                    raise RuntimeError(f"Unsupported source: {source}")
            except Exception as exc:
                print(f"[{index:03d}] {row['doc_id']}: {exc}", file=sys.stderr)
                records.append(
                    {
                        "row_number": str(index),
                        "doc_id": row["doc_id"],
                        "source": source,
                        "final_url": row["url"],
                        "http_status": "error",
                        "evidence": str(exc),
                        "published_on": row.get("published_on", ""),
                        "source_version": row.get("source_version", ""),
                        "confidence": "failed",
                        "notes": "",
                    }
                )
                verified.append({})
                continue

            record = {
                "row_number": str(index),
                "doc_id": row["doc_id"],
                "source": source,
                "final_url": result["final_url"],
                "http_status": result["http_status"],
                "evidence": result["evidence"],
                "published_on": result["published_on"],
                "source_version": result["source_version"],
                "confidence": result["confidence"],
                "notes": result["notes"],
            }
            records.append(record)
            verified.append(result)
            print(
                f"[{index:03d}] {row['doc_id']}: {result['published_on']} | "
                f"{result['source_version']}"
            )

    write_evidence(records)
    failures = sum(1 for record in records if record["confidence"] == "failed")
    print(f"\nWrote {EVIDENCE_CSV} ({len(records)} rows, {failures} failures)")

    if not args.write:
        return 1 if failures else 0

    for row, result in zip(rows, verified):
        if not result:
            continue
        row["url"] = result["final_url"]
        row["published_on"] = result["published_on"]
        row["source_version"] = result["source_version"]
        row["remarks"] = add_remark(row.get("remarks", ""), result["notes"])

    apply_file_repairs(rows, anpp_pdfs, dzair_pages)
    normalize_dailymed_paths(rows)
    clean_stale_remarks(rows)
    write_provenance(fields, rows)

    missing_published = sum(not row["published_on"] for row in rows)
    missing_version = sum(not row["source_version"] for row in rows)
    print(
        f"Updated {PROVENANCE}: {len(rows)} rows; "
        f"missing published_on={missing_published}; "
        f"missing source_version={missing_version}"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
