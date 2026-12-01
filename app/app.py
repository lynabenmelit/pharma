"""Streamlit entry point for DawaCheck."""

from __future__ import annotations

def load_pipeline():
    """Load the local retrieval pipeline."""
    from src.search import rag_pipeline

    return rag_pipeline


def _render_answer(st, question: str, mode: str) -> None:
    pipeline = load_pipeline()
    documents = pipeline.retrieve_documents(question, mode=mode)
    st.info(pipeline.answer_question(question, documents=documents, mode=mode))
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
