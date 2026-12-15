"""Ajoute le refus "disponibilité / stock / prix" à src/search/rag_pipeline.py.

Usage (depuis le dossier pharma/) :
    python apply_availability_patch.py

Le script sauvegarde l'original dans rag_pipeline.py.bak, vérifie que chaque
point d'ancrage existe exactement une fois, puis applique 3 modifications.
Il peut être relancé sans danger (il détecte si c'est déjà appliqué).
"""
from __future__ import annotations

import py_compile
import shutil
import sys
from pathlib import Path

TARGET = Path("src/search/rag_pipeline.py")

FUNCTION_BLOCK = r'''_AVAILABILITY_PATTERN = re.compile(
    r"(?i)(?:\b(?:prix|tarifs?|co[uû]t(?:e|er|s)?|rembours\w*|en stock|stocks?|"
    r"pharmacie de garde|livraison)\b|"
    r"\bo[uù]\s+(?:puis-je\s+|peut-on\s+|trouver\s+)?(?:acheter|trouver)\b|"
    r"\bdisponibles?\b.{0,40}?\b(?:[àa]|au|chez|pr[eè]s de|en pharmacie|dans la ville)\b)"
)


def _is_availability_request(question: str) -> bool:
    """Stock / price / 'where to buy' questions: outside the project scope."""
    return _AVAILABILITY_PATTERN.search(question) is not None


'''

ANCHOR_1 = "def _is_general_out_of_scope_request(question: str) -> bool:\n"

OLD_2 = "    return any(term in normalized for term in out_of_scope_terms)\n"
NEW_2 = (
    "    return _is_availability_request(question) or any(\n"
    "        term in normalized for term in out_of_scope_terms\n"
    "    )\n"
)

OLD_3 = (
    "        return (\n"
    '            "Je ne peux pas répondre à cette question : elle est hors du "\n'
    '            "domaine des informations pharmaceutiques locales."\n'
    "        )\n"
)
NEW_3 = (
    "        if _is_availability_request(question):\n"
    "            return (\n"
    '                "Je ne peux pas répondre : la disponibilité en pharmacie, les "\n'
    '                "stocks et les prix sont hors du périmètre de ce système. "\n'
    '                "Pour savoir si un produit est enregistré en Algérie, consultez "\n'
    '                "la nomenclature officielle ; pour sa disponibilité, contactez "\n'
    '                "une pharmacie."\n'
    "            )\n"
) + OLD_3


def main() -> int:
    if not TARGET.is_file():
        print(f"ERREUR : {TARGET} introuvable. Lancez ce script depuis le dossier pharma/.")
        return 1

    raw = TARGET.read_bytes().decode("utf-8")
    uses_crlf = "\r\n" in raw
    source = raw.replace("\r\n", "\n")

    if "_is_availability_request" in source:
        print("Déjà appliqué : rien à faire.")
        return 0

    for label, anchor in (("fonction", ANCHOR_1), ("retour", OLD_2), ("message", OLD_3)):
        count = source.count(anchor)
        if count != 1:
            print(
                f"ERREUR : point d'ancrage '{label}' trouvé {count} fois (attendu : 1). "
                "Le fichier est différent de celui prévu : aucune modification faite."
            )
            return 1

    patched = source.replace(ANCHOR_1, FUNCTION_BLOCK + ANCHOR_1, 1)
    patched = patched.replace(OLD_2, NEW_2, 1)
    patched = patched.replace(OLD_3, NEW_3, 1)

    shutil.copyfile(TARGET, TARGET.with_name(TARGET.name + ".bak"))
    TARGET.write_bytes(
        (patched.replace("\n", "\r\n") if uses_crlf else patched).encode("utf-8")
    )
    py_compile.compile(str(TARGET), doraise=True)
    print("OK : 3 modifications appliquées (sauvegarde : rag_pipeline.py.bak).")
    return 0


if __name__ == "__main__":
    sys.exit(main())