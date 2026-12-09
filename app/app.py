"""Streamlit entry point for DawaCheck."""

from __future__ import annotations

def load_pipeline():
    """Load the local retrieval pipeline."""
    from src.search import rag_pipeline

    return rag_pipeline


def _render_answer(st, question: str, mode: str) -> None:
    pipeline = load_pipeline()
    trace = pipeline.ExecutionTrace()
    answer = pipeline.answer_question(question, mode=mode, trace=trace)
    st.info(answer)
    with st.expander("Execution trace"):
        st.markdown("**Pipeline steps**")
        st.markdown(
            "\n".join(
                f"{index}. {step}"
                for index, step in enumerate(trace.steps, start=1)
            )
        )

        if trace.retrieved_documents:
            st.markdown("**Retrieved documents / chunks**")
            for document in trace.retrieved_documents:
                st.markdown(f"**{document.title}**")
                st.caption(document.source)
                st.text(document.content)

        if trace.rule_answers:
            st.markdown("**Graph rules and traversed triples**")
            for result in trace.rule_answers:
                st.markdown(f"**{result.status}** — {result.message}")
                if not result.findings:
                    if result.status == "not_found_in_sources":
                        st.caption(
                            "No matching graph relation/path was found. "
                            "This does not prove there is no risk."
                        )
                    elif result.status == "unknown_medicine":
                        st.caption(
                            "Graph traversal was not completed because the "
                            "medicine could not be resolved."
                        )
                for finding in result.findings:
                    if finding.path:
                        st.caption("Path: " + " → ".join(finding.path))
                    for triple in finding.triples:
                        st.code(
                            f"({triple.subject}, {triple.relation}, "
                            f"{triple.object}) — {triple.source_file}"
                        )
                    st.caption(f"Evidence: {finding.passage}")

    documents = trace.retrieved_documents
    if documents:
        st.subheader("Sources utilisées")
        displayed_urls = set()
        for document in documents:
            official_url = getattr(document, "official_url", "")
            if official_url and official_url not in displayed_urls:
                st.markdown(f"- [{official_url}]({official_url})")
                displayed_urls.add(official_url)


def main() -> None:
    """Render the DawaCheck interface."""
    import streamlit as st

    st.set_page_config(page_title="DawaCheck", page_icon="💊")
    st.title("DawaCheck")
    st.caption("Evidence-grounded medicine information assistant")

    mode = st.selectbox(
        "Retrieval mode",
        options=["bm25", "semantic", "hybrid"],
        index=0,
    )
    st.subheader("Check documented medicine interactions")
    st.caption(
        "Graph findings and retrieved passages are combined for the answer. "
        "No matching interaction record does not mean the combination is safe."
    )
    with st.form("medicine_safety_lookup"):
        first_column, second_column = st.columns(2)
        with first_column:
            first_medicine = st.text_input("First medicine")
        with second_column:
            second_medicine = st.text_input("Second medicine")
        check_submitted = st.form_submit_button("Check available sources")

    if check_submitted:
        if not first_medicine.strip() or not second_medicine.strip():
            st.warning("Enter both medicine names to check an interaction.")
        else:
            question = (
                f"Peut-on associer {first_medicine} et {second_medicine} ? "
                "Quel est le niveau de l'interaction ?"
            )
            _render_answer(st, question, mode)

    st.divider()
    question = st.text_area("Ask a question about a medicine")
    if st.button("Search") and question.strip():
        _render_answer(st, question, mode)


if __name__ == "__main__":
    main()
