"""Stop the cleaning step from deleting the ANSM thesaurus.
Run from the repo root:  python apply_fix3.py   (safe to run twice)"""
from pathlib import Path

p = Path("src/extract/prepare.py")
raw = p.read_bytes()
text = raw.decode("utf-8-sig")
nl = "\r\n" if "\r\n" in text else "\n"
t = text.replace("\r\n", "\n")

if "drop_repeated_lines" in t:
    print("[ALREADY DONE] prepare.py")
    raise SystemExit

OLD_DEF = "def clean_text(t: str) -> str:\n"
NEW_DEF = "def clean_text(t: str, drop_repeated_lines: bool = True) -> str:\n"
OLD_BLOCK = '''    counts = {}
    for l in lines:
        if l and len(l) < 80:
            counts[l] = counts.get(l, 0) + 1
    lines = [l for l in lines if not (l and len(l) < 80 and counts[l] >= 3)]  # headers/footers
'''
NEW_BLOCK = '''    if drop_repeated_lines:
        # Strip page headers/footers. Never applied to the ANSM interaction
        # thesaurus, where short lines (partners, severity levels) legitimately
        # repeat hundreds of times.
        counts = {}
        for l in lines:
            if l and len(l) < 80:
                counts[l] = counts.get(l, 0) + 1
        lines = [l for l in lines if not (l and len(l) < 80 and counts[l] >= 3)]
'''
OLD_CALL = '        text = clean_text(p.read_text(encoding="utf-8", errors="ignore"))\n'
NEW_CALL = '''        text = clean_text(
            p.read_text(encoding="utf-8", errors="ignore"),
            drop_repeated_lines=(folder != "ansm"),
        )
'''
missing = [n for n, o in (("def", OLD_DEF), ("block", OLD_BLOCK), ("call", OLD_CALL)) if o not in t]
if missing:
    print("[NOT FOUND   ] your prepare.py differs from GitHub:", missing)
    raise SystemExit
t = t.replace(OLD_DEF, NEW_DEF, 1).replace(OLD_BLOCK, NEW_BLOCK, 1).replace(OLD_CALL, NEW_CALL, 1)
p.write_bytes(t.replace("\n", nl).encode("utf-8"))
print("[APPLIED     ] prepare.py")
print("\nNext: python src\\extract\\prepare.py ; python src\\search\\chunk_documents.py ; python src\\search\\build_faiss_index.py")
