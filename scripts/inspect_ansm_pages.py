import fitz, pathlib
pdf = next(pathlib.Path("data/raw/ansm").glob("*interactions*.pdf"))
doc = fitz.open(pdf)
targets = ["SPIRONOLACTONE", "ACIDE ACETYLSALICYLIQUE"]
out = []
for i, page in enumerate(doc):
    text = page.get_text()
    if any(f"\n{t}\n" in text for t in targets):
        out.append(f"##### PDF page {i+1} - sorted text\n" + page.get_text("text", sort=True))
        out.append(f"##### PDF page {i+1} - blocks\n" + "\n---\n".join(b[4] for b in page.get_text("blocks", sort=True)))
pathlib.Path("ansm_pages.txt").write_text("\n".join(out), encoding="utf-8")
print(len(out) // 2, "pages written")