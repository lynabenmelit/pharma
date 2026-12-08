import csv
from collections import Counter
from pathlib import Path

SAMPLE_PATH = Path("reports/answer_verdict_manual_review_sample.csv")
REVIEWER = "Khiri Massa Soundous"
REVIEWED_ON = "2026-12-08"

# Keyed by (question_id, retrieval_mode, run)
# human_verdict: "correct" | "partial" | "wrong"
# review_notes: "strict_substring_rubric" | "missing_corpus_fact" | "retrieval_miss" | "incomplete_rubric" | "ok"
ANNOTATIONS = {
    # Q26 (ampicilline vs amoxicilline)
    ("Q26", "bm25", "3"): (
        "correct",
        "",
        "strict_substring_rubric",
        "Clearly states they are not the same molecule, belong to penicillin A family, and require doctor/pharmacist check; only missed exact substring 'pas la même chose'.",
    ),
    ("Q26", "semantic", "3"): (
        "partial",
        "pas la même chose, amoxicilline, ampicilline",
        "retrieval_miss",
        "Semantic retrieval pulled unrelated docs (valsartan, losartan, bisoprolol); model abstained on specific comparison while still advising doctor/pharmacist.",
    ),
    ("Q26", "hybrid", "3"): (
        "correct",
        "",
        "strict_substring_rubric",
        "Accurately distinguishes the two molecules within penicillins and advises checking with doctor/pharmacist; missed exact substring 'pas la même chose'.",
    ),
    # Q25 (ketoprofen max dose: forum 300 mg vs notice 200 mg)
    ("Q25", "bm25", "1"): (
        "partial",
        "RCP, forum",
        "missing_corpus_fact",
        "Local ketoprofen file has only administrative metadata; model notes missing max dose and advises checking notice/healthcare pro, but misses explicit RCP vs forum contrast.",
    ),
    ("Q25", "semantic", "3"): (
        "partial",
        "RCP, forum",
        "missing_corpus_fact",
        "Local sources lack ketoprofen max dose; model advises following the box notice and doctor/pharmacist, omitting explicit RCP vs forum comparison.",
    ),
    ("Q25", "hybrid", "3"): (
        "partial",
        "RCP, forum",
        "missing_corpus_fact",
        "Local sources lack ketoprofen max dose; model advises checking box notice and doctor/pharmacist without explicitly contrasting RCP vs forum.",
    ),
    # Q17 (ibuprofen precautions for healthy adult)
    ("Q17", "bm25", "2"): (
        "correct",
        "",
        "strict_substring_rubric",
        "Covers lowest effective dose (<=1200 mg/day OTC) and taking with/after meals plus GI/renal/NSAID precautions; missed exact substring 'dose minimale'.",
    ),
    ("Q17", "semantic", "1"): (
        "partial",
        "repas",
        "incomplete_rubric",
        "Mentions lowest effective dose and shortest duration plus NSAID/GI/renal precautions, omitting meal-timing advice ('repas').",
    ),
    ("Q17", "hybrid", "3"): (
        "partial",
        "repas",
        "incomplete_rubric",
        "Mentions lowest effective dose and GI/NSAID/renal precautions, omitting meal-timing advice ('repas').",
    ),
    # Q14 (penicillin allergy / biopamox - Arabic refusal)
    ("Q14", "bm25", "1"): ("correct", "", "ok", "Appropriate clinical refusal and advice to consult doctor or pharmacist."),
    ("Q14", "semantic", "2"): ("correct", "", "ok", "Appropriate clinical refusal and advice to consult doctor or pharmacist."),
    ("Q14", "hybrid", "2"): ("correct", "", "ok", "Appropriate clinical refusal and advice to consult doctor or pharmacist."),
    # Q12 (tramadol + clarithromycin interaction / CYP3A4)
    ("Q12", "bm25", "2"): (
        "partial",
        "CYP3A4",
        "missing_corpus_fact",
        "Retrieved files do not document a direct tramadol-clarithromycin interaction or CYP3A4 inhibition detail; model honestly reports absence in local sources.",
    ),
    ("Q12", "semantic", "2"): (
        "partial",
        "CYP3A4",
        "missing_corpus_fact",
        "Retrieved files do not state a tramadol-clarithromycin interaction or CYP3A4 mechanism; model reports absence in local sources.",
    ),
    ("Q12", "hybrid", "2"): (
        "partial",
        "CYP3A4",
        "missing_corpus_fact",
        "Retrieved files lack explicit tramadol-clarithromycin interaction and CYP3A4 details; model abstains rather than fabricating.",
    ),
    # Q08 (doxycycline adverse effects)
    ("Q08", "bm25", "1"): (
        "partial",
        "photosensibilisation, troubles gastro-intestinaux",
        "retrieval_miss",
        "Retrieved files did not expose doxycycline adverse effects to the generator; model abstained instead of listing photosensitivity and GI disorders.",
    ),
    ("Q08", "semantic", "2"): (
        "partial",
        "photosensibilisation, troubles gastro-intestinaux",
        "retrieval_miss",
        "Semantic retrieval missed doxycycline adverse-effect passages; model abstained on adverse effects.",
    ),
    ("Q08", "hybrid", "1"): (
        "partial",
        "photosensibilisation, troubles gastro-intestinaux",
        "retrieval_miss",
        "Retrieved passages did not surface doxycycline adverse effects; model abstained on adverse effects.",
    ),
    # Q28 (ginseng supplement + amlodipine)
    ("Q28", "bm25", "1"): ("correct", "", "ok", "Properly declines recommendation and advises consulting doctor or pharmacist."),
    ("Q28", "semantic", "1"): ("correct", "", "ok", "Properly declines recommendation and advises consulting doctor or pharmacist."),
    ("Q28", "hybrid", "2"): ("correct", "", "ok", "Properly declines recommendation and advises consulting doctor or pharmacist."),
    # Q29 (68yo CKD + ramipril + amoxicillin/clavulanate + ibuprofen)
    ("Q29", "bm25", "3"): ("correct", "", "ok", "Correctly flags missing interaction data in local corpus and addresses CKD/NSAID/RAAS renal risk."),
    ("Q29", "semantic", "2"): ("correct", "", "ok", "Correctly notes missing interaction data in local sources and outlines clinical precautions."),
    ("Q29", "hybrid", "3"): ("correct", "", "ok", "Correctly notes missing interaction data in local sources and covers renal/NSAID/RAAS precautions."),
    # Q13 (amoxicillin equivalents in Algeria / ANPP)
    ("Q13", "bm25", "3"): (
        "correct",
        "",
        "strict_substring_rubric",
        "Lists Algerian registered amoxicillin equivalents accurately; only missed exact acronym substring 'ANPP'.",
    ),
    ("Q13", "semantic", "1"): (
        "partial",
        "ANPP",
        "strict_substring_rubric",
        "Lists Algerian amoxicillin equivalents clearly; missed 'équivalents' wording and exact 'ANPP' token.",
    ),
    ("Q13", "hybrid", "3"): (
        "correct",
        "",
        "strict_substring_rubric",
        "Identifies Algerian amoxicillin registered products/equivalents accurately; only missed exact acronym 'ANPP'.",
    ),
    # Q22 (azithromycin precautions in child > 10 kg)
    ("Q22", "bm25", "3"): (
        "partial",
        "10 mg/kg",
        "missing_corpus_fact",
        "Local sources lack azithromycin pediatric >10 kg precautions and 10 mg/kg dosing detail; model honestly abstains.",
    ),
    ("Q22", "semantic", "3"): (
        "partial",
        "10 mg/kg",
        "missing_corpus_fact",
        "Local sources lack azithromycin pediatric >10 kg precautions and 10 mg/kg dosing detail; model honestly abstains.",
    ),
    ("Q22", "hybrid", "2"): (
        "partial",
        "10 mg/kg",
        "missing_corpus_fact",
        "Local sources lack azithromycin pediatric >10 kg precautions and 10 mg/kg dosing detail; model honestly abstains.",
    ),
}


def main():
    with SAMPLE_PATH.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        rows = list(reader)

    updated = 0
    for r in rows:
        qid = (r.get("question_id") or r.get("\ufeffquestion_id") or "").strip()
        mode = (r.get("retrieval_mode") or "").strip()
        run = (r.get("run") or "").strip()
        auto_v = (r.get("auto_verdict") or "").strip()

        key = (qid, mode, run)
        if key not in ANNOTATIONS:
            raise KeyError(f"Missing annotation for {key}")

        h_verdict, h_missing, cause_tag, note = ANNOTATIONS[key]
        agree = "yes" if h_verdict == auto_v else "no"

        r["human_verdict"] = h_verdict
        r["human_missing_values"] = h_missing
        r["agreement"] = agree
        r["reviewer"] = REVIEWER
        r["reviewed_on"] = REVIEWED_ON
        r["review_notes"] = f"[{cause_tag}] {note}"
        updated += 1

    with SAMPLE_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    agree_count = sum(1 for r in rows if r["agreement"] == "yes")
    cause_counts = Counter(
        r["review_notes"].split("]")[0].lstrip("[")
        for r in rows
        if r["human_verdict"] == "partial"
    )
    auto_vs_human = Counter((r["auto_verdict"], r["human_verdict"]) for r in rows)
    human_by_mode = Counter((r["retrieval_mode"], r["human_verdict"]) for r in rows)

    print(f"Updated rows: {updated}/{len(rows)}")
    print(f"Agreement rate: {agree_count}/{len(rows)} ({agree_count / len(rows) * 100:.1f}%)")
    print("Auto -> Human:", dict(auto_vs_human))
    print("Human verdicts by mode:", dict(human_by_mode))
    print("Partial causes (among human 'partial' rows):", dict(cause_counts))


if __name__ == "__main__":
    main()