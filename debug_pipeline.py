from src.search import rag_pipeline as p

trace = p.ExecutionTrace()
answer = p.answer_question(
    "Quel est le dosage de Doliprane 2.4% ?",
    mode="bm25",
    trace=trace,
)
print("ANSWER:\n", answer[:800])
print("\nLLM ERROR:", trace.llm_error)
print("USAGE:", trace.llm_usage)
print("PARAPHRASE ACCEPTED:", trace.citation_report.get("paraphrase_accepted", False))
print("ANSWER BLOCKED:", trace.citation_report.get("answer_blocked"))
print("UNSUPPORTED CLAIMS:", trace.citation_report.get("unsupported_claims"))
print("\nSTEPS:")
for s in trace.steps:
    print("-", s)