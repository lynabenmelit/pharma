"""Clean medicaments_40.xlsx: missing values, duplicates, name + dose normalization, outliers.

Column names in the Excel are guessed by keyword (nom/denomination, dci, dosage, forme...),
so it works even if the headers differ slightly. Run:  python src/normalize/nomenclature.py
"""
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd

from src import prep_config as config
from src.normalize.normalizer import MedicineRecord
from src.normalize.units import dose_to_mg, norm_name


def _slug(c) -> str:
    return norm_name(c).replace(" ", "_")


def _find(cols, *keywords, exclude=()):
    """Return the first column containing one of the keywords.

    ``exclude`` is important for the main workbook: a generic "nom" search
    previously returned ``dci_nom_de_la_substance`` for both the brand and
    the DCI, silently losing every brand name.
    """
    for k in keywords:
        for c in cols:
            if k in c and not any(bad in c for bad in exclude):
                return c
    return None


def _clean_text(value) -> str:
    if value is None or pd.isna(value):
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _split_brands(value: str) -> list[str]:
    brands = []
    for part in re.split(r"[,;]", value):
        brand = re.sub(r"\s+", " ", part).strip(" -|")
        if brand and brand.casefold() not in {"", "n/a", "non renseigne"}:
            brands.append(brand)
    return list(dict.fromkeys(brands))


def _parse_remarks(value) -> tuple[list[str], str, str]:
    """Extract brands, forms and strengths from the workbook's Remarques text.

    The text is human-written, but its markers are stable across the 40 rows:
    ``BRAND, BRAND | Forme(s) : ... | Dosage(s) : ...``.
    """
    text = _clean_text(value)
    if not text:
        return [], "", ""
    parts = [part.strip() for part in text.split("|")]
    brands = _split_brands(parts[0])
    form = ""
    dosages = ""
    for part in parts[1:]:
        form_match = re.match(r"(?i)^formes?\s*:\s*(.+)$", part)
        if form_match:
            form = form_match.group(1).strip().rstrip("). ").strip()
            continue
        dose_match = re.match(r"(?i)^dosages?\s*:\s*(.+)$", part)
        if dose_match:
            dosages = dose_match.group(1).strip()
    dosages = re.sub(r"(?i)\s*\.?\s*source\s*:.*$", "", dosages).strip()
    dosages = dosages.rstrip("). ").strip()
    return brands, form, dosages


def _load_remark_overrides(path: Path | None = None) -> dict[str, dict[str, str]]:
    """Return manually reviewed remarks keyed by normalized DCI.

    The workbook is the source of truth.  Three rows were enriched in an
    earlier, committed version of the clean table with ANPP nomenclature
    details that are still present in local source snapshots.  Those reviewed
    texts are kept in a separate, auditable CSV rather than silently replacing
    the workbook text.
    """
    if path is None:
        path = config.NOMENCLATURE_OVERRIDES
    if not path.is_file():
        return {}
    overrides = pd.read_csv(path, dtype=str).fillna("")
    result: dict[str, dict[str, str]] = {}
    for _, row in overrides.iterrows():
        key = norm_name(row.get("dci", ""))
        if key:
            result[key] = {
                "remarques": _clean_text(row.get("remarques", "")),
                "brands": _clean_text(row.get("brands", "")),
                "form": _clean_text(row.get("form", "")),
                "dosages": _clean_text(row.get("dosages", "")),
            }
    return result


def _dose_values(dosages: str) -> list[str]:
    if not dosages:
        return []
    value = re.sub(r"\[[^\]]*\]", "", dosages).strip(" .)")
    return [
        item.strip(" .)")
        for item in re.split(r",\s*", value)
        if item.strip(" .)")
    ]


def _single_dose_mg(dosages: str) -> float | None:
    values = _dose_values(dosages)
    if len(values) != 1:
        return None
    # A combination such as "500 mg/30 mg" is a product ratio, not one dose.
    if re.search(r"\d\s*(?:mg|g|µg|mcg)\s*/\s*\d", values[0], re.I):
        return None
    return dose_to_mg(values[0])


def clean_nomenclature(df: pd.DataFrame):
    df = df.copy()
    df.columns = [_slug(c) for c in df.columns]
    rep = {"rows_in": len(df)}

    df = df.dropna(how="all")                                         # empty rows
    for c in df.select_dtypes(include=["object", "string"]):          # trim + empty -> NaN
        df[c] = df[c].astype("string").str.strip().replace("", pd.NA)

    brand_c = _find(
        df.columns,
        "nom_de_marque",
        "marque",
        "brand",
        "denomination",
        exclude=("dci", "substance", "remarque"),
    )
    dci_c = _find(
        df.columns,
        "dci",
        "denomination_commune",
        "inn",
        "substance",
        exclude=("nom_de_marque", "remarque"),
    )
    dose_c = _find(df.columns, "dosage", "dose", exclude=("remarque",))
    atc_c = _find(df.columns, "atc", "code_atc")
    form_c = _find(df.columns, "forme", "form", exclude=("remarque",))
    remarks_c = _find(df.columns, "remarques", "remarque")

    # missing values: report them, and drop rows that have neither a brand nor a DCI
    rep["missing_per_column"] = {c: int(n) for c, n in df.isna().sum().items() if n}
    key = [c for c in (brand_c, dci_c) if c]
    if key:
        df = df.dropna(subset=key, how="all")

    # Name normalization (brand vs DCI).  ``brand`` and ``dci`` are always
    # separate output columns so a resolver can never confuse the two.
    if dci_c:
        df[f"{dci_c}_norm"] = df[dci_c].map(norm_name)
    if brand_c:
        df[f"{brand_c}_norm"] = df[brand_c].map(norm_name)
    if dci_c:
        df["dci_missing"] = df[dci_c].isna().astype(int)

    if remarks_c:
        df["remarques_xlsx"] = df[remarks_c].map(_clean_text)
        overrides = _load_remark_overrides()
        if overrides and dci_c:
            df[remarks_c] = [
                overrides.get(norm_name(row[dci_c]), {}).get(
                    "remarques", row[remarks_c]
                )
                for _, row in df.iterrows()
            ]
        parsed = df[remarks_c].map(_parse_remarks)
        df["brands"] = parsed.map(lambda item: ", ".join(item[0]))
        df["brand"] = parsed.map(lambda item: item[0][0] if item[0] else "")
        df["form"] = parsed.map(lambda item: item[1])
        df["dosages"] = parsed.map(lambda item: item[2])
        if overrides and dci_c:
            for index, row in df.iterrows():
                override = overrides.get(norm_name(row[dci_c]))
                if not override:
                    continue
                if override["brands"]:
                    df.at[index, "brands"] = override["brands"]
                    df.at[index, "brand"] = override["brands"].split(",")[0].strip()
                if override["form"]:
                    df.at[index, "form"] = override["form"]
                if override["dosages"]:
                    df.at[index, "dosages"] = override["dosages"]
    else:
        df["brands"] = df[brand_c].map(_clean_text) if brand_c else ""
        df["brand"] = df[brand_c].map(_clean_text) if brand_c else ""
        df["form"] = df[form_c].map(_clean_text) if form_c else ""
        df["dosages"] = df[dose_c].map(_clean_text) if dose_c else ""

    df["form_norm"] = df["form"].map(norm_name)
    df["dosage_mg"] = df["dosages"].map(_single_dose_mg)

    # dose -> mg, outliers, min-max scale
    rep["dose_unparsed"] = int(
        df["dosages"].map(lambda value: bool(value) and _single_dose_mg(value) is None).sum()
    )
    v = df["dosage_mg"].dropna()
    cap = config.MAX_DOSE_MG
    if len(v) >= 8:                                                   # MAD rule when enough data
        med = statistics.median(v)
        mad = statistics.median(abs(x - med) for x in v) or 1.0
        df["dose_outlier"] = ((df["dosage_mg"] - med).abs() / mad > 10).astype(int)
    else:                                                             # tiny list: absolute cap
        df["dose_outlier"] = ((df["dosage_mg"] > cap) | (df["dosage_mg"] <= 0)).astype(int)
    rng = v.max() - v.min() if len(v) else 0
    df["dosage_scaled"] = (df["dosage_mg"] - v.min()) / rng if rng else 0.0
    rep["dose_outliers"] = int(df["dose_outlier"].sum())

    if atc_c:
        df["atc_norm"] = df[atc_c].map(norm_name)
    if dci_c:
        def canonical_key(row):
            dosage = row.get("dosage_mg")
            form = row.get("form_norm", "")
            return MedicineRecord(
                str(row[dci_c]),
                dosage_mg=None if pd.isna(dosage) else float(dosage),
                form=str(form),
            ).canonical_key

        df["canonical_key"] = df.apply(canonical_key, axis=1)

    n = len(df)
    df = df.drop_duplicates(subset=[c for c in df.columns if c != "dci_missing"])
    rep["duplicates_removed"] = n - len(df)
    rep["rows_out"] = len(df)
    return df, rep


def main():
    df, rep = clean_nomenclature(pd.read_excel(config.NOMENCLATURE_XLSX))
    df.to_csv(config.NOMENCLATURE_CLEAN_CSV, index=False, encoding="utf-8")
    print(rep)


if __name__ == "__main__":
    main()
