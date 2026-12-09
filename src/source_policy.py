"""Shared authority ordering for local pharmaceutical evidence."""

from __future__ import annotations

import unicodedata


SOURCE_PRECEDENCE = {
    "nomenclature": 1,
    "anpp": 2,
    "ansm": 3,
    "bdpm": 3,
    "dailymed": 4,
    "dzair-pharma": 5,
}


def source_priority(source: str) -> int:
    normalized = unicodedata.normalize("NFKD", source).casefold()
    normalized = "".join(
        character
        for character in normalized
        if not unicodedata.combining(character) and character.isalnum()
    )
    for source_name, priority in SOURCE_PRECEDENCE.items():
        key = "".join(character for character in source_name if character.isalnum())
        if key in normalized:
            return priority
    return 99
