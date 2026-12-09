"""Small local dose-unit tool used for transparent unit conversion."""

from __future__ import annotations

from dataclasses import dataclass


MASS_TO_MG = {
    "mg": 1.0,
    "g": 1000.0,
    "mcg": 0.001,
    "ug": 0.001,
    "µg": 0.001,
}


@dataclass(frozen=True)
class DoseCheckResult:
    status: str
    input_value: float
    input_unit: str
    normalized_value_mg: float | None = None
    message: str = ""


def check_dose(value: float, unit: str) -> DoseCheckResult:
    """Convert a positive mass dose to mg without making a dosing recommendation."""
    try:
        numeric_value = float(value)
    except (TypeError, ValueError):
        return DoseCheckResult(
            status="fallback",
            input_value=0.0,
            input_unit=str(unit),
            message="Valeur numérique non valide.",
        )

    normalized_unit = str(unit).strip().lower().replace("microgram", "mcg")
    if not numeric_value > 0:
        return DoseCheckResult(
            status="fallback",
            input_value=numeric_value,
            input_unit=normalized_unit,
            message="La valeur doit être strictement positive.",
        )

    factor = MASS_TO_MG.get(normalized_unit)
    if factor is None:
        return DoseCheckResult(
            status="fallback",
            input_value=numeric_value,
            input_unit=normalized_unit,
            message=f"Conversion indisponible pour l'unité « {normalized_unit} ».",
        )

    normalized_value = numeric_value * factor
    return DoseCheckResult(
        status="success",
        input_value=numeric_value,
        input_unit=normalized_unit,
        normalized_value_mg=normalized_value,
        message=f"{numeric_value:g} {normalized_unit} = {normalized_value:g} mg",
    )
