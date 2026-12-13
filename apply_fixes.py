"""Apply the pharma fixes by content (tolerant of CRLF and local differences).
Run from the repo root:  python apply_fixes.py
Safe to run twice. Each step prints APPLIED, ALREADY DONE or NOT FOUND."""
import re
from pathlib import Path

ROOT = Path.cwd()
AINS_ARA2_ROW = ('therapeutic_class_ains,therapeutic_class,interacts_with:PE,therapeutic_class_ara2,'
    'therapeutic_class,data/text/ansm/ansm_thesaurus_interactions_2023-09.txt,3,2026-11-12,'
    '"+ ANTI-INFLAMMATOIRES NON STÉROÏDIENS Précaution d\'emploi Hydrater le malade et surveiller '
    'la fonction rénale en début de traitement et régulièrement pendant l’association."')


def load(rel):
    p = ROOT / rel
    if not p.exists():
        return None, None, None
    raw = p.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    nl = "\r\n" if "\r\n" in text else "\n"
    return p, text.replace("\r\n", "\n"), (nl, bom)


def save(p, text, meta):
    nl, bom = meta
    data = text.replace("\n", nl).encode("utf-8")
    p.write_bytes((b"\xef\xbb\xbf" if bom else b"") + data)


def report(step, status):
    print(f"[{status:12}] {step}")


# 1. medicine_rules.py : RuleAnswer.drugs + not-found carries the drugs
p, t, m = load("src/reasoning/medicine_rules.py")
if p is None:
    report("medicine_rules.py", "NOT FOUND")
else:
    if "drugs: tuple[str, ...]" in t:
        report("RuleAnswer.drugs field", "ALREADY DONE")
    else:
        pat = re.compile(r"(class RuleAnswer:.*?findings: tuple\[Finding, \.\.\.\] = field\(default_factory=tuple\)\n)", re.S)
        if pat.search(t):
            t = pat.sub(lambda mo: mo.group(1) + "    drugs: tuple[str, ...] = field(default_factory=tuple)\n", t, 1)
            report("RuleAnswer.drugs field", "APPLIED")
        else:
            report("RuleAnswer.drugs field", "NOT FOUND")
    old = ('        if not findings:\n            return RuleAnswer("not_found_in_sources", NOT_FOUND)\n'
           '        findings.sort(')
    new = ('        if not findings:\n            return RuleAnswer(\n'
           '                "not_found_in_sources", NOT_FOUND, drugs=(name_a, name_b)\n            )\n'
           '        findings.sort(')
    if "drugs=(name_a, name_b)" in t:
        report("check_interaction passes drugs", "ALREADY DONE")
    elif old in t:
        t = t.replace(old, new, 1); report("check_interaction passes drugs", "APPLIED")
    else:
        report("check_interaction passes drugs", "NOT FOUND")
    save(p, t, m)

# 2. rag_pipeline.py : relevance check
HELPER = '''def _answer_names_every_drug(answer: str, drugs: Sequence[str]) -> bool:
    """True when the answer mentions each resolved drug of an interaction pair."""
    normalized_answer = normalize_name(answer)
    for drug in drugs:
        normalized_drug = normalize_name(drug)
        if not normalized_drug:
            continue
        first_word = normalized_drug.split()[0]
        if normalized_drug not in normalized_answer and (
            first_word not in normalized_answer
        ):
            return False
    return True


_NO_INTERACTION_INFO = (
    "Aucune information sur cette association n'a été trouvée dans les "
    "sources locales. L'absence d'information ne prouve pas l'absence de "
    "risque : consultez le RCP et un professionnel de santé."
)


'''
OLD_ELSE = '''        else:
            answer = (
                "Constats déterministes du graphe :\\n"
                f"{graph_summary}"
                f"\\n\\nRéponse fondée sur les sources :\\n{answer}"
            )
'''
NEW_ELSE = '''        else:
            checked_drugs = tuple(
                drug
                for result in rule_answers
                if result.status == "not_found_in_sources"
                for drug in result.drugs
            )
            if checked_drugs and not _answer_names_every_drug(
                answer, checked_drugs
            ):
                citation_report["off_topic_answer_dropped"] = True
                if trace is not None:
                    trace.steps.append(
                        "Dropped the model answer: it does not mention every "
                        "drug of the interaction question."
                    )
                answer = (
                    "Constats déterministes du graphe :\\n"
                    f"{graph_summary}\\n\\n{_NO_INTERACTION_INFO}"
                )
            else:
                answer = (
                    "Constats déterministes du graphe :\\n"
                    f"{graph_summary}"
                    f"\\n\\nRéponse fondée sur les sources :\\n{answer}"
                )
'''
p, t, m = load("src/search/rag_pipeline.py")
if p is None:
    report("rag_pipeline.py", "NOT FOUND")
else:
    if "_answer_names_every_drug" in t:
        report("relevance check", "ALREADY DONE")
    elif "def _rule_summary(\n" in t and OLD_ELSE in t:
        t = t.replace("def _rule_summary(\n", HELPER + "def _rule_summary(\n", 1)
        t = t.replace(OLD_ELSE, NEW_ELSE, 1)
        save(p, t, m); report("relevance check", "APPLIED")
    else:
        report("relevance check (your rag_pipeline.py differs from GitHub)", "NOT FOUND")

# 3. CSV rows
def ensure_row(rel, test_key, anchor_prefix, new_row, after=True, step=""):
    p, t, m = load(rel)
    if p is None:
        report(f"{rel} {step}", "NOT FOUND"); return None
    if test_key in t:
        report(f"{rel} {step}", "ALREADY DONE"); return False
    lines = t.split("\n")
    if anchor_prefix is None:
        while lines and lines[-1] == "":
            lines.pop()
        lines.append(new_row); lines.append("")
    else:
        idx = next((i for i, l in enumerate(lines) if l.startswith(anchor_prefix)), None)
        if idx is None:
            report(f"{rel} {step}", "NOT FOUND"); return None
        lines.insert(idx + 1, new_row)
    save(p, "\n".join(lines), m); report(f"{rel} {step}", "APPLIED"); return True

LOS = "active_ingredient_losartan,active_ingredient,belongs_to,therapeutic_class_ara2"
for rel in ("data/graph/triples_p2.csv", "data/graph/triples_merged.csv"):
    p, t, m = load(rel)
    if p is None:
        report(f"{rel} valsartan", "NOT FOUND"); continue
    row = next((l for l in t.split("\n") if l.startswith(LOS)), None)
    if row is None:
        report(f"{rel} valsartan (no losartan ARA2 row)", "NOT FOUND"); continue
    ensure_row(rel, "active_ingredient_valsartan,active_ingredient,belongs_to,therapeutic_class_ara2",
               LOS, row.replace("active_ingredient_losartan", "active_ingredient_valsartan", 1),
               step="valsartan")

AINS_KEY = "therapeutic_class_ains,therapeutic_class,interacts_with:PE,therapeutic_class_ara2"
p3_added = ensure_row("data/graph/triples_p3.csv", AINS_KEY, None, AINS_ARA2_ROW, step="AINS+ARA2")
merged_added = ensure_row("data/graph/triples_merged.csv", AINS_KEY, None, AINS_ARA2_ROW, step="AINS+ARA2")

# 4. test_graph_validator.py counts (only when a row was really added)
p, t, m = load("tests/test_graph_validator.py")
if p is None:
    report("test_graph_validator.py", "NOT FOUND")
else:
    changed = False
    def bump(fn_name, old, new):
        global t, changed
        pat = re.compile(r"(def " + fn_name + r"\(.*?self\.assertEqual\(row_count, )" + str(old) + r"\)", re.S)
        mo = pat.search(t)
        if mo:
            t = t[:mo.start()] + mo.group(1) + str(new) + ")" + t[mo.end():]; changed = True
            report(f"{fn_name} count {old}->{new}", "APPLIED")
        else:
            report(f"{fn_name} count {old}->{new}", "SKIPPED (already other value)")
    bump("test_p2_triples_match_the_vocabulary_and_sources", 89, 90)
    bump("test_p3_interaction_triples_match_the_vocabulary_and_sources", 5, 6)
    if changed:
        save(p, t, m)

# 5. Q12 in test_questions.json
p, t, m = load("tests/test_questions.json")
if p is None:
    report("test_questions.json", "NOT FOUND")
else:
    reps = [
        ("Association déconseillée ou nécessitant des précautions majeures (inhibition du métabolisme du tramadol par les inhibiteurs puissants du CYP3A4 comme la clarithromycine, augmentant le risque de surdosage et de convulsions).",
         "Non trouvé dans nos sources : le thésaurus ANSM 2023-09 ne liste pas d'interaction entre le tramadol et la clarithromycine. L'absence d'information ne prouve pas l'absence de risque : consulter le RCP et un professionnel de santé."),
        ("Tramadol et inhibiteurs du CYP3A4.", "Aucune entrée tramadol + clarithromycine dans le thésaurus ANSM 2023-09."),
        ("Interaction métabolique.", "Paire absente du thésaurus ANSM 2023-09 : le système doit répondre « non trouvé » sans inventer de niveau (CYP3A4 non classé dans la source)."),
    ]
    done = 0
    for a, b in reps:
        if a in t:
            t = t.replace(a, b, 1); done += 1
    ev = re.compile(r'("expected_values":\s*\[\s*)"tramadol",\s*"clarithromycine",\s*"CYP3A4"(\s*\])')
    if ev.search(t):
        t = ev.sub(lambda mo: mo.group(1) + '"Non trouvé", "ne prouve pas", "professionnel de santé"' + mo.group(2), t, 1)
        done += 1
    if done:
        save(p, t, m); report(f"Q12 updated ({done} of 4 fields)", "APPLIED")
    else:
        report("Q12", "ALREADY DONE or NOT FOUND")

# 6. New tests in test_rag_pipeline.py
NEW_TESTS = '''    @patch(
        "src.search.rag_pipeline.ask",
        return_value=(
            "La dose de losartan chez l'enfant est de 0,7 mg/kg. [dailymed_losartan.txt]"
        ),
    )
    def test_interaction_answer_not_naming_every_drug_is_dropped(self, ask):
        title = "dailymed_losartan.txt"
        document = rag_pipeline.SourceDocument(
            title=title,
            content="La dose de losartan chez l'enfant est de 0,7 mg/kg.",
            source="",
        )
        trace = rag_pipeline.ExecutionTrace()

        answer = rag_pipeline.answer_question(
            "Peut-on associer le naproxène et le losartan ? Quel est le niveau "
            "de l'interaction ?",
            documents=[document],
            rule_answers=[
                RuleAnswer(
                    "not_found_in_sources",
                    "Non trouvé dans nos sources.",
                    drugs=("naproxene", "losartan"),
                )
            ],
            trace=trace,
        )

        self.assertNotIn("0,7 mg/kg", answer)
        self.assertNotIn("Réponse fondée sur les sources", answer)
        self.assertIn("Aucune information sur cette association", answer)
        self.assertTrue(trace.citation_report["off_topic_answer_dropped"])

    def test_answer_names_every_drug_accepts_both_and_rejects_one(self):
        drugs = ("naproxene", "losartan")

        self.assertTrue(
            rag_pipeline._answer_names_every_drug(
                "Naproxène et losartan : aucune information.", drugs
            )
        )
        self.assertFalse(
            rag_pipeline._answer_names_every_drug(
                "Dose de losartan chez l'enfant.", drugs
            )
        )

'''
p, t, m = load("tests/test_rag_pipeline.py")
marker = "    def test_hybrid_rejects_invalid_bm25_weight(self):"
if p is None:
    report("test_rag_pipeline.py", "NOT FOUND")
elif "test_interaction_answer_not_naming_every_drug_is_dropped" in t:
    report("new tests", "ALREADY DONE")
elif marker in t:
    save(p, t.replace(marker, NEW_TESTS + marker, 1), m); report("new tests", "APPLIED")
else:
    report("new tests", "NOT FOUND")

print("\nDone. Now run:  python -m unittest discover -s tests")

