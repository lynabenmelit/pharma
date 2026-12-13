"""Streamlit entry point for DawaCheck."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def load_pipeline():
    """Load the local retrieval pipeline."""
    from src.search import rag_pipeline

    return rag_pipeline


def _source_metadata(document) -> tuple[str, str, str, str]:
    """Return provenance metadata matching a retrieved source document."""
    provenance = PROJECT_ROOT / "data" / "provenance.csv"
    try:
        with provenance.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except (OSError, UnicodeError, csv.Error):
        return "", "", "", ""

    title = Path(document.title).name.casefold()
    source = str(getattr(document, "source", "")).replace("\\", "/").casefold()
    for row in rows:
        raw_path = str(row.get("raw_path") or "").replace("\\", "/").casefold()
        text_path = str(row.get("text_path") or "").replace("\\", "/").casefold()
        if title in raw_path or title in text_path or title == Path(raw_path).name or title == Path(text_path).name:
            if not source or not text_path or source in text_path or text_path in source:
                return (
                    str(row.get("authority_level") or ""),
                    str(row.get("collected_on") or ""),
                    str(row.get("published_on") or ""),
                    str(row.get("source_version") or ""),
                )
    return "", "", "", ""


def _apply_styles(st) -> None:
    st.markdown(
        """
        <style>
        :root {
            --dc-ink: #e8f0ed;
            --dc-muted: #a8b8b2;
            --dc-green: #77d7b5;
            --dc-green-dark: #5fc7a3;
            --dc-paper: #0d1516;
            --dc-surface: #152122;
            --dc-input: #101b1c;
            --dc-border: #2b3b3a;
        }
        [data-testid="stAppViewContainer"] {
            background:
                radial-gradient(ellipse at 12% 0%, #18312d 0, transparent 36rem),
                var(--dc-paper);
            color: var(--dc-ink);
        }
        [data-testid="stMain"],
        [data-testid="stMarkdownContainer"],
        [data-testid="stMarkdownContainer"] p,
        [data-testid="stWidgetLabel"] p,
        [data-testid="stText"],
        label {
            color: var(--dc-ink);
        }
        [data-testid="stHeader"] {
            background: transparent;
        }
        .block-container {
            max-width: 1080px;
            padding-top: 2.5rem;
            padding-bottom: 4rem;
        }
        h1, h2, h3 {
            color: var(--dc-ink);
            letter-spacing: -0.035em;
        }
        [data-testid="stCaptionContainer"] p {
            color: var(--dc-muted);
        }
        [data-testid="stVerticalBlockBorderWrapper"] {
            background: var(--dc-surface);
            border-color: var(--dc-border);
            border-radius: 20px;
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.16);
        }
        [data-testid="stTextInput"] input,
        [data-testid="stTextArea"] textarea {
            border: 1px solid var(--dc-border);
            border-radius: 12px;
            background-color: var(--dc-input);
            color: var(--dc-ink);
            caret-color: var(--dc-green);
        }
        [data-testid="stTextInput"] input::placeholder,
        [data-testid="stTextArea"] textarea::placeholder {
            color: #9aaba5;
            opacity: 1;
        }
        [data-testid="stSelectbox"] [data-baseweb="select"] > div {
            border-color: var(--dc-border);
            border-radius: 12px;
            background-color: var(--dc-input);
            color: var(--dc-ink);
        }
        [data-testid="stTextInput"] input:focus,
        [data-testid="stTextArea"] textarea:focus {
            border-color: var(--dc-green);
            box-shadow: 0 0 0 1px var(--dc-green);
        }
        .stButton > button,
        [data-testid="stFormSubmitButton"] > button {
            min-height: 2.8rem;
            border: 1px solid var(--dc-green);
            border-radius: 12px;
            background: var(--dc-green);
            color: #10211d;
            font-weight: 650;
            transition: background 120ms ease, border-color 120ms ease;
        }
        .stButton > button:hover,
        [data-testid="stFormSubmitButton"] > button:hover {
            border-color: var(--dc-green-dark);
            background: var(--dc-green-dark);
            color: #10211d;
        }
        [data-testid="stExpander"] {
            border-color: var(--dc-border);
            border-radius: 14px;
            background: var(--dc-surface);
        }
        .dc-hero {
            display: flex;
            align-items: flex-start;
            gap: 1.1rem;
            margin: 0 0 1.8rem;
            padding: 1.6rem 1.8rem;
            border: 1px solid var(--dc-border);
            border-radius: 24px;
            background: linear-gradient(120deg, #18302c, #111b1c 78%);
        }
        .dc-mark {
            display: grid;
            flex: 0 0 2.8rem;
            width: 2.8rem;
            height: 2.8rem;
            place-items: center;
            border-radius: 14px;
            background: var(--dc-green);
            color: #10211d;
            font-size: 1.6rem;
            font-weight: 500;
        }
        .dc-eyebrow {
            margin: 0 0 0.35rem;
            color: var(--dc-green);
            font-size: 0.76rem;
            font-weight: 700;
            letter-spacing: 0.12em;
            text-transform: uppercase;
        }
        .dc-hero h1 {
            margin: 0;
            font-size: clamp(1.8rem, 4vw, 2.55rem);
            line-height: 1.12;
        }
        .dc-hero p:last-child {
            max-width: 42rem;
            margin: 0.6rem 0 0;
            color: var(--dc-muted);
            line-height: 1.55;
        }
        @media (max-width: 640px) {
            .block-container {
                padding: 1.2rem 1rem 2.5rem;
            }
            .dc-hero {
                gap: 0.8rem;
                padding: 1.2rem;
                border-radius: 18px;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_answer(st, question: str, mode: str, agent_mode: bool = False) -> None:
    pipeline = load_pipeline()
    trace = pipeline.ExecutionTrace()
    answer = pipeline.answer_question(
        question,
        mode=mode,
        trace=trace,
        agent_mode=agent_mode,
    )
    st.subheader("Réponse courte")
    st.info(answer.replace("\n", "  \n"))
    st.caption("Explication et réponse vérifiée ci-dessus.")
    if trace.llm_error:
        st.warning(
            "The LLM is unavailable. The app used standard local retrieval and "
            "verified source evidence where possible. See the execution trace "
            "for the provider error."
        )
    with st.expander("Execution trace"):
        if trace.tool_calls:
            st.markdown("**Real tool calls**")
            for tool_call in trace.tool_calls:
                st.markdown(f"**{tool_call['tool']}**")
                st.caption(f"Input: {tool_call['input']}")
                st.caption(
                    f"Output: {tool_call['output']} "
                    f"(status: {tool_call['status']})"
                )
        st.markdown("**Pipeline steps**")
        st.markdown(
            "\n".join(
                f"{index}. {step}"
                for index, step in enumerate(trace.steps, start=1)
            )
        )
        st.markdown(f"**LLM model:** `{trace.llm_model}`")
        if trace.llm_usage:
            st.json(trace.llm_usage)
        if trace.citation_report:
            st.markdown("**Citation verification**")
            if trace.citation_report["ungrounded_flagged"]:
                st.error(
                    "Unverified model claims were blocked. The remaining answer "
                    "contains only deterministic graph findings or a safe fallback."
                )
            elif trace.citation_report["unsupported_citations_removed"]:
                st.warning(
                    "Unsupported citations were replaced with matching local sources."
                )
            st.json(trace.citation_report)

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
                authority, collected_on, published_on, source_version = _source_metadata(document)
                label = document.title
                metadata = [
                    f"autorité {authority}" if authority else "",
                    f"collectée le {collected_on}" if collected_on else "",
                    f"publiée le {published_on}" if published_on else "",
                    f"version {source_version}" if source_version else "",
                ]
                suffix = " · ".join(item for item in metadata if item)
                st.markdown(
                    f"- [{label}]({official_url})"
                    + (f" — {suffix}" if suffix else "")
                )
                displayed_urls.add(official_url)

    st.subheader("Confiance et limites")
    if trace.citation_report:
        if trace.citation_report.get("partially_verified"):
            removed_count = int(trace.citation_report.get("removed_claims_count") or 0)
            st.warning(
                f"{removed_count} affirmation(s) n'ont pas pu être vérifiées "
                "et ont été retirées de la réponse."
            )
        ungrounded = bool(trace.citation_report.get("ungrounded_flagged"))
        unsupported = bool(trace.citation_report.get("unsupported_citations_removed"))
        if ungrounded or unsupported:
            st.warning(
                "Confiance limitée : certaines formulations ont été bloquées ou "
                "remplacées par des passages locaux vérifiés."
            )
        else:
            st.success("Confiance : réponse appuyée par des citations locales vérifiées.")
    else:
        st.warning(
            "Confiance limitée : aucune vérification détaillée de citations "
            "n'est disponible pour cette réponse."
        )
    st.caption(
        "Les informations locales ne remplacent pas une notice officielle, "
        "ni l'avis d'un médecin ou d'un pharmacien. Vérifiez la version du produit "
        "et les conditions individuelles avant toute décision."
    )


def main() -> None:
    """Render the DawaCheck interface."""
    import streamlit as st
    from src.tools.dose_checker import check_dose

    st.set_page_config(
        page_title="DawaCheck",
        page_icon="💊",
        layout="wide",
    )
    _apply_styles(st)
    st.markdown(
        """
        <section class="dc-hero">
            <div class="dc-mark" aria-hidden="true">+</div>
            <div>
                <p class="dc-eyebrow">DawaCheck · local medicine information</p>
                <h1>Clear answers, grounded in sources.</h1>
                <p>Explore medicine information with the evidence and reasoning
                shown alongside each answer.</p>
            </div>
        </section>
        """,
        unsafe_allow_html=True,
    )

    with st.container(border=True):
        st.subheader("Dose unit checker")
        st.caption(
            "Convert a mass dose between mg, g, µg and mcg. "
            "This tool does not recommend a dose."
        )
        dose_column, unit_column, action_column = st.columns([1, 1, 1])
        with dose_column:
            dose_value = st.number_input(
                "Dose value",
                min_value=0.0,
                value=0.0,
                step=0.1,
                format="%.4f",
            )
        with unit_column:
            dose_unit = st.selectbox(
                "Unit",
                options=["mg", "g", "µg", "mcg"],
            )
        with action_column:
            st.markdown("<div style='height: 1.8rem'></div>", unsafe_allow_html=True)
            check_dose_submitted = st.button(
                "Convert to mg",
                use_container_width=True,
            )

        if check_dose_submitted:
            dose_result = check_dose(dose_value, dose_unit)
            if dose_result.status == "success":
                st.success(dose_result.message)
            else:
                st.warning(dose_result.message)
            with st.expander("Tool input and output"):
                input_column, output_column = st.columns(2)
                with input_column:
                    st.markdown("**Input**")
                    st.caption(f"Value: {dose_value:g}")
                    st.caption(f"Unit: {dose_unit}")
                with output_column:
                    st.markdown("**Output**")
                    st.caption(f"Tool: dose unit checker")
                    st.caption(f"Status: {dose_result.status}")
                    if dose_result.normalized_value_mg is not None:
                        st.caption(
                            f"Value in mg: {dose_result.normalized_value_mg:g}"
                        )
                    if dose_result.status == "fallback":
                        st.caption(f"Fallback: {dose_result.message}")

    with st.container(border=True):
        st.subheader("Check a documented interaction")
        st.caption(
            "Compare two medicines against local graph records and source texts. "
            "No matching record does not mean the combination is safe."
        )
        with st.form("medicine_safety_lookup"):
            first_column, second_column = st.columns(2)
            with first_column:
                first_medicine = st.text_input(
                    "First medicine",
                    placeholder="e.g. ibuprofen",
                )
            with second_column:
                second_medicine = st.text_input(
                    "Second medicine",
                    placeholder="e.g. spironolactone",
                )
            mode_column, button_column = st.columns([1, 1])
            with mode_column:
                interaction_mode = st.selectbox(
                    "Search method",
                    options=["bm25", "semantic", "hybrid"],
                    index=0,
                    key="interaction_search_mode",
                    help="Choose how local text sources are searched.",
                )
            with button_column:
                st.markdown("<div style='height: 1.8rem'></div>", unsafe_allow_html=True)
                check_submitted = st.form_submit_button(
                    "Check interaction",
                    use_container_width=True,
                )

    if check_submitted:
        if not first_medicine.strip() or not second_medicine.strip():
            st.warning("Please enter both medicine names.")
        else:
            question = (
                f"Peut-on associer {first_medicine} et {second_medicine} ? "
                "Quel est le niveau de l'interaction ?"
            )
            _render_answer(st, question, interaction_mode)

    with st.container(border=True):
        st.subheader("Ask about a medicine")
        st.caption(
            "Search local medicine sources. For personal treatment decisions, "
            "ask a pharmacist or doctor."
        )
        agent_mode = st.checkbox(
            "Use autonomous search agent (up to 5 passages)",
            value=False,
            help=(
                "The model may only choose the local search_documents tool. "
                "The answer still uses the usual source and citation checks."
            ),
        )
        question_mode = st.selectbox(
            "Search method",
            options=["bm25", "semantic", "hybrid"],
            index=0,
            key="question_search_mode",
            help="Choose how local text sources are searched.",
        )
        question = st.text_area(
            "Your question",
            placeholder="What does the leaflet say about ...?",
            label_visibility="collapsed",
        )
        if st.button("Search local sources", use_container_width=True) and question.strip():
            _render_answer(
                st,
                question,
                question_mode,
                agent_mode=agent_mode,
            )


if __name__ == "__main__":
    main()
