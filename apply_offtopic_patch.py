"""Ajoute un filtre général "question hors sujet" à src/search/rag_pipeline.py.

Prérequis : apply_availability_patch.py déjà appliqué.
Usage (depuis le dossier pharma/) :
    python apply_offtopic_patch.py

Règle : une question est acceptée seulement si elle nomme un médicament connu
(nomenclature) OU utilise le vocabulaire des médicaments (posologie, interaction,
contre-indication, effets indésirables, générique, ATC...). Sinon -> refus.
Les salutations / "qui es-tu ?" reçoivent un message d'aide.
Sauvegarde : rag_pipeline.py.bak2. Relançable sans danger.
"""
from __future__ import annotations

import py_compile
import shutil
import sys
from pathlib import Path

TARGET = Path("src/search/rag_pipeline.py")

HELPER_BLOCK = r'''_FOLD_EXTRA = str.maketrans({"ة": "ه", "ى": "ي"})


def _fold_text(text: str) -> str:
    """Lowercase, strip accents and Arabic diacritics/hamza variants."""
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", text.casefold())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return stripped.translate(_FOLD_EXTRA)


_PHARMA_VOCAB_LATIN = re.compile(
    r"(?<![a-z0-9])(?:"
    r"medicaments?|medicines?|medications?|drugs?|pills?|tablets?|capsules?|"
    r"dci|atc|rcp|notice|leaflet|"
    r"posologie|posologique|posology|dosage|dosing|dose|doses|"
    r"comprimes?|gelules?|sirop|suppositoires?|injectables?|pommade|collyre|"
    r"interactions?|interag\w*|interact\w*|associer|association|"
    r"contre-?indications?|contraindications?|indications?|indicated|"
    r"effets?\s+(?:indesirables?|secondaires?)|side\s+effects?|adverse|"
    r"generiques?|generic|princeps|equivalents?|substance\s+active|"
    r"principe\s+actif|active\s+ingredient|excipients?|"
    r"antalgiques?|analgesics?|anti-?inflammatoires?|antibiotiques?|"
    r"antibiotics?|antihypertenseurs?|antihypertensives?|"
    r"ains|nsaids?|ieca|iec|ara\s*2|ara\s*ii|"
    r"grossesse|enceinte|allaitement|pregnan\w*|breastfeeding|"
    r"surdosage|overdose|therapeutique|therapeutic|pharmaceutique\w*|"
    r"pharmacolog\w*|pharmacocinet\w*|toxicite|"
    r"thesaurus|ansm|anpp|dailymed|nomenclature"
    r")(?![a-z0-9])"
)
_PHARMA_VOCAB_ARABIC = tuple(
    _fold_text(term)
    for term in (
        "دواء", "أدوية", "جرعة", "جرعات", "تداخل", "تفاعل", "جانبية",
        "جانبي", "موانع", "استطباب", "نشرة", "مضاد حيوي", "مضادات حيوية",
        "مسكن", "خافض", "حساسية", "حسيسة", "أقراص", "قرص", "كبسول", "حقن",
        "شراب", "جنيس", "بديل",
    )
)
_SOURCE_NAME_WORDS = frozenset({
    "anpp", "dailymed", "dzairpharma", "ansm", "thesaurus", "interactions",
    "nomenclature", "adulte", "adult", "enfant", "enfants", "pediatrique",
    "txt", "text", "clean",
})
_SALT_WORDS = frozenset({
    "chlorhydrate", "monohydrate", "sodique", "hemihydrate", "dihydrate",
    "potassique", "calcique", "magnesique", "maleate", "besilate",
    "mesilate", "sulfate", "phosphate", "acetate", "tartrate", "citrate",
    "succinate", "fumarate", "bromhydrate", "anhydre", "hydrate",
})


@lru_cache(maxsize=1)
def _known_medicine_names() -> frozenset[str]:
    """Folded names of every medicine in the local nomenclature and graph."""
    raw: set[str] = set(_load_nomenclature_brand_aliases())
    raw.update(_load_nomenclature_brand_aliases().values())
    for record in _load_medicine_resolver().records:
        raw.update((record.dci, record.brand, record.atc))
        raw.update(getattr(record, "extra_aliases", ()))
    raw.update(_load_medicine_rules().brand_to_drug)
    # Brand names also appear in the corpus file names (e.g. "anpp_..._Doliprane
    # 2.4%.txt", "dzairPharma_IBUPRANE.txt") and in the catalog's drug column.
    catalog = ROOT / "data" / "clean_docs.csv"
    with catalog.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            raw.add(row.get("drug_norm", ""))
            raw.update(
                part
                for part in re.split(r"[\\/_\s.]+", row.get("file", ""))
                if _fold_text(part) not in _SOURCE_NAME_WORDS
            )
    names: set[str] = set()
    for value in raw:
        folded = " ".join(re.findall(r"[a-z0-9]+", _fold_text(str(value))))
        if len(folded) >= 4:
            names.add(folded)
        for token in folded.split():
            if len(token) >= 7 and token not in _SALT_WORDS:
                names.add(token)
    return frozenset(names)


def _mentions_known_medicine(question: str) -> bool:
    tokens = re.findall(r"[a-z0-9]+", _fold_text(question))
    names = _known_medicine_names()
    return any(
        " ".join(tokens[start:start + size]) in names
        for size in (1, 2, 3, 4)
        for start in range(len(tokens) - size + 1)
    )


def _has_pharma_vocabulary(question: str) -> bool:
    folded = _fold_text(question)
    return bool(_PHARMA_VOCAB_LATIN.search(folded)) or any(
        term in folded for term in _PHARMA_VOCAB_ARABIC
    )


def _is_off_topic_request(question: str) -> bool:
    """True when the question names no known medicine and uses no medicine
    vocabulary (capital cities, sport, code, jokes, chit-chat...)."""
    return not (
        _mentions_known_medicine(question) or _has_pharma_vocabulary(question)
    )


_AVAILABILITY_EXTRA_PATTERN = re.compile(
    r"(?<![a-z0-9])(?:prices?|costs?|how\s+much\s+(?:is|does|are)|"
    r"where\s+(?:can\s+i\s+|to\s+)(?:buy|find|get)|in\s+stock|out\s+of\s+stock|"
    r"available\s+(?:at|near|in\s+(?:the\s+)?(?:pharmac\w*|city|town|stores?|shops?))|"
    r"pharmacy\s+near)(?![a-z0-9])|"
    r"سعر|ثمن|كم\s+يكلف|اين\s+اجد|اين\s+اشتري|متوفر"
)

_GREETING_PATTERN = re.compile(
    r"^(?:bonjour|bonsoir|salut|coucou|hello|hi|hey|salam|slm|"
    r"merci(?:\s+beaucoup)?|thanks?(?:\s+you)?|thank\s+you|"
    r"qui\s+es\s+tu|qui\s+etes\s+vous|who\s+are\s+you|"
    r"que\s+sais\s+tu\s+faire|que\s+peux\s+tu\s+faire|que\s+fais\s+tu|"
    r"a\s+quoi\s+sers?\s+tu|what\s+can\s+you\s+do|how\s+does\s+this\s+work|"
    r"comment\s+(?:ca\s+marche|utiliser)|aide|help)\b"
)
_GREETING_ARABIC = tuple(
    _fold_text(term)
    for term in ("مرحبا", "أهلا", "السلام", "سلام", "شكرا", "من أنت", "ماذا تفعل")
)


def _is_greeting_or_help_request(question: str) -> bool:
    """Short greetings / 'who are you' with no medicine content."""
    if _mentions_known_medicine(question) or _has_pharma_vocabulary(question):
        return False
    folded = _fold_text(question).strip()
    if len(folded) > 60:
        return False
    plain = " ".join(re.findall(r"[a-z0-9]+", folded))
    return bool(_GREETING_PATTERN.match(plain)) or any(
        folded.startswith(term) for term in _GREETING_ARABIC
    )


_HELP_MESSAGES = {
    "fr": (
        "Bonjour ! Je suis DawaCheck, un outil de recherche documentaire sur "
        "les médicaments. Posez-moi une question sur un médicament de la base "
        "locale : forme et dosage, indications, contre-indications, "
        "posologie, effets indésirables, interactions ou équivalents. Chaque "
        "réponse cite sa source ; je ne remplace ni un médecin ni un "
        "pharmacien."
    ),
    "en": (
        "Hello! I am DawaCheck, a document-search tool about medicines. Ask "
        "me about a medicine in the local database: form and strength, "
        "indications, contraindications, dosage, side effects, interactions "
        "or equivalents. Every answer cites its source; I do not replace a "
        "doctor or a pharmacist."
    ),
    "ar": (
        "مرحبًا! أنا DawaCheck، أداة بحث في وثائق الأدوية. اسألني عن دواء في "
        "القاعدة المحلية: الشكل والجرعة، الاستطباب، موانع الاستعمال، "
        "التداخلات أو الآثار الجانبية. كل إجابة تذكر مصدرها، ولا أغني عن "
        "الطبيب أو الصيدلي."
    ),
}
_OFF_TOPIC_MESSAGES = {
    "fr": (
        "Je ne peux pas répondre à cette question : elle est hors du domaine "
        "des informations pharmaceutiques locales. Je réponds uniquement aux "
        "questions sur les médicaments de la base (indications, "
        "contre-indications, posologie, interactions, effets indésirables, "
        "équivalents)."
    ),
    "en": (
        "I cannot answer this question: it is outside the local "
        "pharmaceutical information. I only answer questions about the "
        "medicines in the database (indications, contraindications, dosage, "
        "interactions, side effects, equivalents)."
    ),
    "ar": (
        "لا أستطيع الإجابة على هذا السؤال لأنه خارج نطاق المعلومات الدوائية "
        "المحلية. أجيب فقط عن أسئلة الأدوية الموجودة في القاعدة."
    ),
}


'''

ANCHOR_DEF = "def _is_general_out_of_scope_request(question: str) -> bool:\n"

OLD_AVAIL_RETURN = "    return _AVAILABILITY_PATTERN.search(question) is not None\n"
NEW_AVAIL_RETURN = (
    "    return (\n"
    "        _AVAILABILITY_PATTERN.search(question) is not None\n"
    "        or _AVAILABILITY_EXTRA_PATTERN.search(_fold_text(question)) is not None\n"
    "    )\n"
)

OLD_RETURN = (
    "    return _is_availability_request(question) or any(\n"
    "        term in normalized for term in out_of_scope_terms\n"
    "    )\n"
)
NEW_RETURN = (
    "    return (\n"
    "        _is_availability_request(question)\n"
    "        or any(term in normalized for term in out_of_scope_terms)\n"
    "        or _is_off_topic_request(question)\n"
    "    )\n"
)

OLD_MESSAGE = (
    "        return (\n"
    '            "Je ne peux pas répondre à cette question : elle est hors du "\n'
    '            "domaine des informations pharmaceutiques locales."\n'
    "        )\n"
)
NEW_MESSAGE = "        return _OFF_TOPIC_MESSAGES[answer_language(question)]\n"

OLD_BLOCK = (
    "    if _is_general_out_of_scope_request(question):\n"
    "        if trace is not None:\n"
    '            trace.steps.append("Request refused: outside the pharmaceutical scope.")\n'
)
NEW_BLOCK = (
    "    if _is_greeting_or_help_request(question):\n"
    "        if trace is not None:\n"
    '            trace.steps.append("Greeting or help request: capabilities described.")\n'
    "        return _HELP_MESSAGES[answer_language(question)]\n"
) + OLD_BLOCK


def main() -> int:
    if not TARGET.is_file():
        print(f"ERREUR : {TARGET} introuvable. Lancez ce script depuis le dossier pharma/.")
        return 1
    raw = TARGET.read_bytes().decode("utf-8")
    uses_crlf = "\r\n" in raw
    source = raw.replace("\r\n", "\n")

    if "_is_off_topic_request" in source:
        print("Déjà appliqué : rien à faire.")
        return 0
    if "_is_availability_request" not in source:
        print("ERREUR : appliquez d'abord apply_availability_patch.py.")
        return 1

    for label, anchor in (
        ("def", ANCHOR_DEF),
        ("disponibilité", OLD_AVAIL_RETURN),
        ("retour", OLD_RETURN),
        ("message", OLD_MESSAGE),
        ("bloc", OLD_BLOCK),
    ):
        count = source.count(anchor)
        if count != 1:
            print(
                f"ERREUR : point d'ancrage '{label}' trouvé {count} fois (attendu : 1). "
                "Aucune modification faite."
            )
            return 1

    patched = source.replace(ANCHOR_DEF, HELPER_BLOCK + ANCHOR_DEF, 1)
    patched = patched.replace(OLD_AVAIL_RETURN, NEW_AVAIL_RETURN, 1)
    patched = patched.replace(OLD_RETURN, NEW_RETURN, 1)
    patched = patched.replace(OLD_MESSAGE, NEW_MESSAGE, 1)
    patched = patched.replace(OLD_BLOCK, NEW_BLOCK, 1)

    shutil.copyfile(TARGET, TARGET.with_name(TARGET.name + ".bak2"))
    TARGET.write_bytes(
        (patched.replace("\n", "\r\n") if uses_crlf else patched).encode("utf-8")
    )
    py_compile.compile(str(TARGET), doraise=True)
    print("OK : filtre hors-sujet appliqué (sauvegarde : rag_pipeline.py.bak2).")
    update_placeholder_test_questions()
    return 0


# Les tests unitaires utilisent des questions bidon sans médicament : le nouveau
# filtre les refuserait. On leur ajoute simplement "sur un médicament".
TEST_FILE = Path("tests/test_rag_pipeline.py")
PLACEHOLDER_QUESTIONS = (
    ('"Question ordinaire"', '"Question ordinaire sur un médicament"'),
    ('"Question de recherche"', '"Question de recherche sur un médicament"'),
    ('"Question sans sources locales"', '"Question sans sources locales sur un médicament"'),
)


def update_placeholder_test_questions() -> None:
    if not TEST_FILE.is_file():
        print(f"(info) {TEST_FILE} introuvable : tests non modifiés.")
        return
    raw = TEST_FILE.read_bytes().decode("utf-8")
    text = raw
    for old, new in PLACEHOLDER_QUESTIONS:
        text = text.replace(old, new)
    if text == raw:
        print("(info) tests/test_rag_pipeline.py : rien à mettre à jour.")
        return
    shutil.copyfile(TEST_FILE, TEST_FILE.with_name(TEST_FILE.name + ".bak2"))
    TEST_FILE.write_bytes(text.encode("utf-8"))
    print("OK : questions bidon de tests/test_rag_pipeline.py mises à jour.")


if __name__ == "__main__":
    sys.exit(main())