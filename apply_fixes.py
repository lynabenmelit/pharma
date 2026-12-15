"""Apply the DawaCheck answer-blocking fixes to your two files.

Run from the repository root (the folder that contains `src/`):

    python apply_fixes.py

Files patched (a .bak copy is saved next to each one first):
    src/verify/citations.py
    src/search/rag_pipeline.py

What it fixes
1. One unverifiable sentence no longer blocks the whole answer: the verified
   sentences are kept and a short note says that some claims were removed.
2. Section headings ("Réponse courte", "Explication"...) are no longer
   checked as factual claims.
3. Cited paraphrases are accepted (the existing number / unit / negation
   checks in citations.py still protect doses), and the prompt no longer
   forces word-for-word copying.
4. If a complete verified local extraction exists (adverse effects,
   indications, graph findings), a partial model answer never replaces it.

Safe to run twice: already-patched files are detected and skipped.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path.cwd()

CITATIONS = ROOT / "src" / "verify" / "citations.py"
PIPELINE = ROOT / "src" / "search" / "rag_pipeline.py"

# --------------------------------------------------------------------------
# citations.py
# --------------------------------------------------------------------------
CITATIONS_PATCHES = [
    # 1. never treat section headings as factual claims
    (
        "skip_headings",
        '''        content = without_citations[len(prefix):].strip()
        if not content:
            if explicit_citations:
                removed_unsupported_citations.extend(
                    citation
                    for citation in explicit_citations
                    if citation not in document_titles
                )
            continue
''',
        '''        content = without_citations[len(prefix):].strip()
        if not content:
            if explicit_citations:
                removed_unsupported_citations.extend(
                    citation
                    for citation in explicit_citations
                    if citation not in document_titles
                )
            continue
        # Section headings are not factual claims: they must never block an
        # answer (DAWACHECK-FIX: skip_headings).
        if re.fullmatch(
            r"(?i)\\W*(?:r[ée]ponse(?:\\s+courte)?|explication|short\\s+answer|"
            r"explanation|answer|الإجابة|الاجابة|الشرح)\\W*",
            content,
        ):
            continue
''',
    ),
    # 2. new keyword argument
    (
        "allow_partial_signature",
        '''    strict_ungrounded: bool = False,
    allow_paraphrase: bool = False,
) -> tuple[str, dict[str, object]]:
''',
        '''    strict_ungrounded: bool = False,
    allow_paraphrase: bool = False,
    allow_partial: bool = False,
) -> tuple[str, dict[str, object]]:
''',
    ),
    # 3. keep the verified part of an answer instead of blocking everything
    (
        "partial_answer_block",
        '''        if not para_report["unsupported_claims"]:
            cleaned, report = para_cleaned, para_report
            report["paraphrase_accepted"] = True
    unsupported_claims = report["unsupported_claims"]
    if unsupported_claims:
        if strict_ungrounded:
''',
        '''        if not para_report["unsupported_claims"]:
            cleaned, report = para_cleaned, para_report
            report["paraphrase_accepted"] = True
        elif (
            allow_partial
            and para_report["claims_supported"] > report["claims_supported"]
        ):
            # DAWACHECK-FIX: keep the paraphrased claims that did verify.
            cleaned, report = para_cleaned, para_report
            report["paraphrase_accepted"] = True
    unsupported_claims = report["unsupported_claims"]
    if (
        unsupported_claims
        and allow_partial
        and not strict_ungrounded
        and report["claims_supported"] > 0
    ):
        # DAWACHECK-FIX: partial_answer_block. Keep the sentences that were
        # verified and drop only the unverifiable ones, instead of replacing
        # the whole answer by a refusal.
        report["answer_blocked"] = False
        report["partial_answer"] = True
        report["dropped_claims"] = unsupported_claims
        report["source_sentences_recovered"] = recovered_count
        cleaned = (
            f"{cleaned}\\n\\n"
            "Certaines affirmations n'ont pas pu être vérifiées dans les "
            "sources et ont été retirées de cette réponse."
        )
        return cleaned, report
    if unsupported_claims:
        if strict_ungrounded:
''',
    ),
]

# --------------------------------------------------------------------------
# rag_pipeline.py
# --------------------------------------------------------------------------
PIPELINE_PATCHES = [
    # 1. prompt: no forced section titles (they were checked as claims)
    (
        "prompt_sections",
        '''    Réponds dans la langue de la question, brièvement, avec les sections « Réponse
    courte » puis « Explication » (traduis ces intitulés si nécessaire).
''',
        '''    Réponds dans la langue de la question, de façon claire et brève, sans titres
    de section.
''',
    ),
    # 2. prompt: paraphrase allowed, facts must stay identical
    (
        "prompt_paraphrase",
        '''Pour chaque affirmation factuelle, copie une phrase exacte des sources, sans
paraphrase, et place sa citation à la fin de la phrase. Une phrase par ligne.
''',
        '''Rédige avec tes propres mots, en restant fidèle aux sources : n'ajoute aucun
fait absent des extraits et ne modifie ni les chiffres, ni les doses, ni les
unités, ni les noms de médicaments, ni les négations. Termine chaque phrase
factuelle par la citation [nom_du_fichier] de la source qui la soutient. Une
phrase par ligne.
''',
    ),
    # 3. prompt: wording of the "not found" instruction
    (
        "prompt_not_found",
        '''Si aucune phrase exacte ne répond à la question, indique-le sans compléter.
''',
        '''Si les extraits ne répondent pas à la question, indique-le sans compléter.
''',
    ),
    # 4. enforcement call: allow cited paraphrase and partial answers
    (
        "enforce_call",
        '''    answer, citation_report = enforce_answer_citations(
        draft_answer,
        all_documents,
        allow_paraphrase=False,
    )
''',
        '''    answer, citation_report = enforce_answer_citations(
        draft_answer,
        all_documents,
        allow_paraphrase=True,
        allow_partial=True,
    )
    # DAWACHECK-FIX: a partial model answer must never replace a complete
    # verified local extraction or the deterministic graph evidence.
    if citation_report.get("partial_answer") and (
        adverse_effect_answer
        or indication_document
        or any(result.findings for result in rule_answers or ())
    ):
        citation_report["answer_blocked"] = True
''',
    ),
]


def patch_file(path: Path, patches: list[tuple[str, str, str]]) -> bool:
    if not path.is_file():
        print(f"[ERREUR] Fichier introuvable : {path}")
        print("         Lancez le script depuis la racine du dépôt "
              "ou passez-la en argument : python apply_fixes.py CHEMIN")
        return False

    raw = path.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    crlf = "\r\n" in text
    text = text.replace("\r\n", "\n")

    changed = False
    ok = True
    for name, old, new in patches:
        if new in text:
            print(f"  = {name}: déjà appliqué")
            continue
        count = text.count(old)
        if count != 1:
            print(f"  ! {name}: texte à remplacer trouvé {count} fois "
                  "(attendu : 1). Fichier modifié depuis ma lecture ?")
            ok = False
            continue
        text = text.replace(old, new)
        changed = True
        print(f"  + {name}: appliqué")

    if not ok:
        print(f"[ANNULÉ] {path.name} n'a pas été modifié (une correction "
              "n'a pas pu être appliquée).")
        return False

    if changed:
        backup = path.with_suffix(path.suffix + ".bak")
        if not backup.exists():
            shutil.copy2(path, backup)
        if crlf:
            text = text.replace("\n", "\r\n")
        data = text.encode("utf-8")
        if has_bom:
            data = b"\xef\xbb\xbf" + data
        path.write_bytes(data)
        print(f"[OK] {path.name} corrigé (sauvegarde : {backup.name})")
    else:
        print(f"[OK] {path.name} était déjà à jour")
    return True


def main() -> int:
    print(f"Racine du dépôt : {ROOT}\n")
    print("src/verify/citations.py")
    first = patch_file(CITATIONS, CITATIONS_PATCHES)
    print("\nsrc/search/rag_pipeline.py")
    second = patch_file(PIPELINE, PIPELINE_PATCHES)
    if first and second:
        print("\nTerminé. Supprimez cache/llm_cache.json puis relancez l'app "
              "(les anciennes réponses en cache utilisent l'ancien prompt).")
        return 0
    print("\nCertaines corrections ont échoué : voir les messages ci-dessus.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
