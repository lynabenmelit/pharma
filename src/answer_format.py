"""Shared answer structure and verified source-catalog metadata."""

from __future__ import annotations

import csv
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parents[1]
PROVENANCE = ROOT / "data" / "provenance.csv"

_HEADER_ALIASES = {
    "short": {"short answer", "reponse courte", "respuesta breve"},
    "explanation": {"explanation", "explication", "explicacion"},
    "sources": {"sources", "sources and authority", "sources et autorite"},
    "confidence": {"confidence", "confiance"},
    "limits": {"limits", "limitations", "limites"},
}
_METADATA_FIELDS = (
    "source",
    "source_version",
    "published_on",
    "collected_on",
    "url",
)


def answer_language(question: str) -> str:
    if re.search(r"[\u0600-\u06ff]", question):
        return "ar"
    normalized = unicodedata.normalize("NFKD", question).encode(
        "ascii", "ignore"
    ).decode().casefold()
    tokens = set(re.findall(r"[a-z]+", normalized))
    french = {
        "avec", "comment", "dans", "des", "du", "est", "effets", "et",
        "interactions", "je", "la", "le", "les", "ne", "pas", "peut",
        "pour", "quelle", "quelles", "quel", "quels", "sans", "sont",
        "trouve", "une",
    }
    if tokens.intersection(french):
        return "fr"
    english = {
        "a", "an", "the", "what", "which", "who", "where", "when", "why",
        "how", "is", "are", "can", "could", "do", "does", "should", "i",
        "my", "me", "you", "of", "for", "with", "and", "or", "to", "in",
        "on", "hello", "hi", "write", "tell", "give", "much", "many",
        "take", "dose", "side",
    }
    # Projet francophone : on ne passe en anglais que sur des mots anglais clairs.
    return "en" if tokens.intersection(english) else "fr"


@lru_cache(maxsize=1)
def _metadata_by_title() -> dict[str, dict[str, str]]:
    grouped: dict[str, list[dict[str, str]]] = {}
    with PROVENANCE.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            for value in (row.get("text_path", ""), row.get("doc_id", "")):
                if not value:
                    continue
                metadata = {
                    field: (row.get(field) or "").strip()
                    for field in _METADATA_FIELDS
                }
                for key in {Path(value).name.casefold(), Path(value).stem.casefold()}:
                    grouped.setdefault(key, []).append(metadata)

    result: dict[str, dict[str, str]] = {}
    for key, rows in grouped.items():
        result[key] = {
            field: next(iter(values)) if len(values) == 1 else ""
            for field in _METADATA_FIELDS
            if (values := {row[field] for row in rows if row[field]})
        }
    return result


def source_metadata_for(title: str) -> dict[str, str]:
    metadata = _metadata_by_title()
    return (
        metadata.get(Path(title).name.casefold())
        or metadata.get(Path(title).stem.casefold())
        or {}
    )


def _normalise_header(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode(
        "ascii", "ignore"
    ).decode().casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", normalized).split())


def _answer_sections(answer: str) -> tuple[str | None, str | None]:
    sections: dict[str, list[str]] = {}
    active: str | None = None
    aliases = {
        alias: section
        for section, names in _HEADER_ALIASES.items()
        for alias in names
    }
    for line in answer.splitlines():
        match = re.match(r"^\s*(?:\*\*)?([^:*]{2,45})(?:\*\*)?\s*:\s*(.*)$", line)
        section = aliases.get(_normalise_header(match.group(1))) if match else None
        if section:
            active = section
            sections.setdefault(section, [])
            if match.group(2).strip() and section in {"short", "explanation"}:
                sections[section].append(match.group(2).strip())
            continue
        if active in {"short", "explanation"}:
            sections[active].append(line)

    short = "\n".join(sections.get("short", ())).strip() or None
    explanation = "\n".join(sections.get("explanation", ())).strip() or None
    return short, explanation


def _split_unstructured_answer(answer: str) -> tuple[str, str]:
    body = answer.strip()
    if not body:
        return "", ""
    first_line, separator, remainder = body.partition("\n")
    first_sentence = re.split(r"(?<=[.!?])\s+", first_line.strip(), maxsplit=1)
    short = first_sentence[0].strip()
    rest_of_line = first_line.strip()[len(short):].strip()
    # A leading section number ("4.8.") is a heading, not an answer: promote
    # the rest of the line to the short answer instead of showing "4.8.".
    if rest_of_line and re.fullmatch(r"\d+(?:\.\d+)*\.?", short):
        promoted = re.split(r"(?<=[.!?])\s+", rest_of_line, maxsplit=1)
        short = promoted[0].strip()
        rest_of_line = (
            promoted[1].strip() if len(promoted) > 1 else ""
        )
    # A lone section heading as the whole first line ("ADVERSE REACTIONS",
    # "Effets indésirables", optionally numbered/bulleted/cited) is not an
    # answer either: promote the next content line to the short answer.
    heading_text = re.sub(r"\[[^\]]+\]", "", short)
    heading_text = unicodedata.normalize("NFKD", heading_text).encode(
        "ascii", "ignore"
    ).decode().casefold()
    heading_text = " ".join(re.sub(r"[^a-z0-9]+", " ", heading_text).split())
    if heading_text in {
        "adverse reactions",
        "effets indesirables",
        "4 8 effets indesirables",
        "6 adverse reactions",
    } and remainder.strip():
        following_lines = remainder.strip().splitlines()
        short = following_lines[0].strip()
        remainder = "\n".join(following_lines[1:])
        rest_of_line = ""
    if rest_of_line and re.fullmatch(r"(?:\s*\[[^\]]+\])+", rest_of_line):
        short = f"{short} {rest_of_line}"
        rest_of_line = ""
    explanation_parts = [part for part in (rest_of_line, remainder.strip()) if part]
    return short, "\n".join(explanation_parts)


def _source_line(title: str, language: str) -> str:
    metadata = source_metadata_for(title)
    if language == "fr":
        labels = {
            "authority": "autorité",
            "version": "version",
            "published": "publication",
            "collected": "collecte",
            "missing": "non renseigné dans le catalogue local",
        }
    elif language == "ar":
        labels = {
            "authority": "الجهة",
            "version": "الإصدار",
            "published": "تاريخ النشر",
            "collected": "تاريخ الجمع",
            "missing": "غير مذكور في الفهرس المحلي",
        }
    else:
        labels = {
            "authority": "authority",
            "version": "version",
            "published": "published",
            "collected": "collected",
            "missing": "not provided in local catalog",
        }
    fields = [
        f"{labels['authority']}: {metadata['source']}"
        if metadata.get("source")
        else f"{labels['authority']}: {labels['missing']}",
        f"{labels['version']}: {metadata['source_version']}"
        if metadata.get("source_version")
        else f"{labels['version']}: {labels['missing']}",
        f"{labels['published']}: {metadata['published_on']}"
        if metadata.get("published_on")
        else f"{labels['published']}: {labels['missing']}",
        f"{labels['collected']}: {metadata['collected_on']}"
        if metadata.get("collected_on")
        else f"{labels['collected']}: {labels['missing']}",
    ]
    return f"- [{title}] — " + "; ".join(fields)


def format_final_answer(
    answer: str,
    question: str,
    source_titles: Iterable[str],
    *,
    confidence: str | None = None,
    limits: str | None = None,
    short_answer: str | None = None,
) -> str:
    language = answer_language(question)
    parsed_short, parsed_explanation = _answer_sections(answer)
    if not short_answer:
        short_answer = parsed_short
    explanation = parsed_explanation
    if not short_answer:
        short_answer, explanation = _split_unstructured_answer(answer)
    elif not explanation:
        explanation = answer.strip()

    titles = list(dict.fromkeys(title.strip() for title in source_titles if title.strip()))
    if language == "fr":
        headings = ("Réponse courte", "Explication", "Sources et autorité", "Confiance", "Limites")
        no_answer = "Aucune réponse vérifiée n'est disponible."
        no_sources = "Aucune source locale vérifiée."
        confidence_text = confidence or (
            "Modérée : les éléments cités ont été vérifiés, sans évaluer le risque individuel."
            if titles
            else "Faible : aucune source locale vérifiée ne répond à la question."
        )
        limits_text = limits or (
            "Réponse limitée aux sources locales citées; elle ne constitue pas un avis médical personnalisé."
            if titles
            else (
                "Il ne s'agit pas d'une évaluation médicale personnalisée."
                if "absence de risque" in answer.casefold()
                else "L'absence d'information locale ne prouve pas l'absence de risque."
            )
        )
    elif language == "ar":
        headings = ("إجابة موجزة", "التوضيح", "المصادر والجهة", "الثقة", "الحدود")
        no_answer = "لا تتوفر إجابة موثقة."
        no_sources = "لا توجد مصادر محلية موثقة."
        confidence_text = confidence or (
            "متوسطة: تم التحقق من الاستشهادات، ولا تمثل تقديراً للمخاطر الفردية."
            if titles
            else "منخفضة: لا يوجد مصدر محلي موثق يجيب عن السؤال."
        )
        limits_text = limits or (
            "الإجابة مقتصرة على المصادر المحلية المذكورة وليست نصيحة طبية شخصية."
            if titles
            else (
                "هذه ليست تقييماً طبياً فردياً."
                if "عدم وجود خطر" in answer
                else "عدم العثور على معلومات لا يثبت عدم وجود خطر."
            )
        )
    else:
        headings = ("Short answer", "Explanation", "Sources and authority", "Confidence", "Limits")
        no_answer = "No verified answer is available."
        no_sources = "No verified local source was retrieved."
        confidence_text = confidence or (
            "Moderate: cited statements passed source checks; this does not assess individual risk."
            if titles
            else "Low: no verified local source answers the question."
        )
        limits_text = limits or (
            "Limited to the cited local sources; this is not individualized medical advice."
            if titles
            else (
                "This is not an individualized medical assessment."
                if "does not establish that there is no risk" in answer.casefold()
                else "Missing local information does not prove that no risk exists."
            )
        )

    source_lines = [_source_line(title, language) for title in titles] or [f"- {no_sources}"]
    return "\n\n".join(
        (
            f"{headings[0]}: {short_answer or no_answer}",
            f"{headings[1]}:\n{explanation or no_answer}",
            f"{headings[2]}:\n" + "\n".join(source_lines),
            f"{headings[3]}: {confidence_text}",
            f"{headings[4]}: {limits_text}",
        )
    )
