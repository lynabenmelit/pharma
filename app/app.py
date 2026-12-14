"""Streamlit entry point for DawaCheck."""

from __future__ import annotations

import csv
import io
import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def load_pipeline():
    """Load the local retrieval pipeline."""
    from src.search import rag_pipeline

    return rag_pipeline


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


def _render_source_conflicts(st, question: str) -> None:
    """Show annotated disagreements and the source that was retained."""
    from src.reconcile.curated_conflicts import find_conflicts_for_question

    conflicts = find_conflicts_for_question(question)
    if not conflicts:
        return

    st.subheader("Désaccords entre sources")
    st.caption(
        "Le système affiche le désaccord, retient la source la plus fiable "
        "et signale l'autre valeur. La priorité appliquée est : nomenclature "
        "nationale, RCP ANPP, ANSM/BDPM, DailyMed, puis DzairPharma. "
        "Annotations IA en attente de validation par un pharmacien."
    )
    for conflict in conflicts:
        title = f"{conflict['conflict_id']} — {conflict['topic']}"
        if conflict["same_scope"] == "yes":
            st.warning(title)
        else:
            st.info(title)
        st.caption(
            f"Médicament : {conflict['dci']} · Type : {conflict['kind']} · "
            f"Périmètre comparable : {conflict['same_scope']}"
        )

        if conflict["selected_source"] in {"a", "b"}:
            side = conflict["selected_source"]
            other = "b" if side == "a" else "a"
            selected_column, flagged_column = st.columns(2)
            with selected_column:
                st.markdown(
                    f"**Retenu : {conflict[f'source_{side}']}** "
                    f"(priorité {conflict['selected_priority']})"
                )
                st.caption(
                    f"{conflict[f'source_{side}_value']} · "
                    f"{Path(conflict[f'source_{side}_file']).name} "
                    f"({conflict[f'source_{side}_locator']})"
                )
                st.text(conflict[f"source_{side}_passage"])
            with flagged_column:
                st.markdown(
                    f"**Signalé comme différent : "
                    f"{conflict[f'source_{other}']}**"
                )
                st.caption(
                    f"{conflict[f'source_{other}_value']} · "
                    f"{Path(conflict[f'source_{other}_file']).name} "
                    f"({conflict[f'source_{other}_locator']})"
                )
                st.text(conflict[f"source_{other}_passage"])
        else:
            first_column, second_column = st.columns(2)
            for column, side in (
                (first_column, "a"),
                (second_column, "b"),
            ):
                with column:
                    st.markdown(f"**Valeur conservée : {conflict[f'source_{side}']}**")
                    st.caption(
                        f"{conflict[f'source_{side}_value']} · "
                        f"{Path(conflict[f'source_{side}_file']).name} "
                        f"({conflict[f'source_{side}_locator']})"
                    )
                    st.text(conflict[f"source_{side}_passage"])

        st.caption(f"Résolution : {conflict['resolution']}")
        if conflict["notes"]:
            st.caption(f"Note : {conflict['notes']}")


def _model_alone_citation_check(text: str) -> dict[str, object]:
    """Check whether citations in a model-alone answer exist in the corpus."""
    import re as _re

    cited = sorted(set(_re.findall(r"\[([^\]\[]+\.txt)\]", text)))
    corpus_names = {
        path.name.casefold()
        for path in (PROJECT_ROOT / "data" / "text_clean").rglob("*.txt")
    }
    existing = [name for name in cited if name.casefold() in corpus_names]
    unknown = [name for name in cited if name.casefold() not in corpus_names]
    return {"cited": cited, "existing": existing, "unknown": unknown}


def _render_model_alone_comparison(st, question: str) -> None:
    """Ask the LLM the same question with NO local sources, for contrast.

    This is the presentation requirement “comparer avec le modèle seul”:
    the model's unverified answer is shown next to the grounded system
    answer, and any [file.txt] citations it invents are checked against
    the local corpus file names.
    """
    from src.llm import MODEL, LLMUnavailableError, ask

    st.subheader("Comparaison avec le modèle seul")
    st.caption(
        "Même question posée au seul modèle de langage, sans aucune source "
        "locale. Cette réponse n'est PAS vérifiée : ne l'utilisez pas comme "
        "source. Le système, lui, ne cite que des passages exacts."
    )
    if not st.button(
        "Interroger le modèle seul (sans sources)",
        key="model_alone_comparison",
        use_container_width=True,
    ):
        return
    usage: dict[str, int] = {}
    try:
        text = ask(
            question,
            system=(
                "Tu es un assistant médical. Réponds brièvement à la question "
                "avec tes connaissances générales. Ne cite aucune source que "
                "tu n'as pas réellement consultée."
            ),
            usage=usage,
        )
    except LLMUnavailableError as error:
        st.warning(
            f"Modèle seul indisponible : {error}. "
            "Sans clé API et sans réponse en cache pour cette question, "
            "aucune comparaison n'est possible — le système local, lui, "
            "a répondu ci-dessus à partir des sources."
        )
        return
    st.text(text)
    check = _model_alone_citation_check(text)
    st.caption(f"Modèle : {MODEL} · usage LLM : {usage}")
    if check["unknown"]:
        st.warning(
            f"{len(check['existing'])}/{len(check['cited'])} citation(s) "
            "renvoient à des fichiers réellement présents dans le corpus "
            f"local ; citations introuvables localement : "
            + ", ".join(check["unknown"])
            + " — elles ne peuvent pas être vérifiées."
        )
    elif check["cited"]:
        st.caption(
            f"{len(check['existing'])}/{len(check['cited'])} citation(s) "
            "existent dans le corpus local (existence du fichier seulement "
            "— le contenu cité n'a pas été vérifié ici)."
        )
    else:
        st.caption(
            "Aucune citation [fichier] dans la réponse du modèle seul : "
            "rien à vérifier localement."
        )


def _render_answer(st, question: str, mode: str, agent_mode: bool = False) -> None:
    """Compute the answer and store it in session state for re-display."""
    pipeline = load_pipeline()
    trace = pipeline.ExecutionTrace()
    answer = pipeline.answer_question(
        question,
        mode=mode,
        trace=trace,
        agent_mode=agent_mode,
    )
    st.session_state["last_qa"] = {
        "question": question,
        "answer": answer,
        "trace": trace,
    }


def _display_answer(st, question: str, answer: str, trace) -> None:
    """Render a previously computed answer (survives button reruns)."""
    st.info(answer.replace("\n", "  \n"))
    _render_source_conflicts(st, question)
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
        st.caption(
            "Chaque source est cliquable lorsque son URL officielle est "
            "connue ; le passage exact utilisé est affiché ci-dessous."
        )
        seen: set[tuple[str, str]] = set()
        for document in documents:
            key = (document.title, document.content[:200])
            if key in seen:
                continue
            seen.add(key)
            with st.expander(
                f"{document.title} — {document.source}",
                expanded=False,
            ):
                official_url = getattr(document, "official_url", "")
                if official_url:
                    st.markdown(f"[Source officielle]({official_url})")
                st.caption(
                    f"Passage exact ({len(document.content)} caractères)"
                )
                st.text(document.content)

    _render_model_alone_comparison(st, question)


def _render_new_questions_results(st) -> None:
    """Show the audit's new adversarial questions and their outcomes."""
    import pandas as pd

    path = PROJECT_ROOT / "reports" / "new_manual_tests.csv"
    st.markdown("**Questions neuves — audit adversarial (36 questions)**")
    if not path.is_file():
        st.caption(f"Résultats introuvables : {path}")
        return
    try:
        frame = pd.read_csv(path, dtype=str).fillna("")
    except Exception as error:  # keep the page usable if the CSV is broken
        st.caption(f"Lecture impossible ({error}) : {path}")
        return
    passed = int((frame.get("checker_verdict", "") == "PASS").sum())
    blocked = int((frame.get("answer_blocked", "") == "True").sum())
    flagged = int((frame.get("conflict_ids", "").str.strip() != "").sum()) \
        if "conflict_ids" in frame else 0
    st.markdown(
        f"**{passed}/{len(frame)} vérifications automatiques PASS · "
        f"{blocked} réponses bloquées par le garde-fou citations · "
        f"{flagged} questions avec désaccord de sources signalé**"
    )
    st.caption(
        "Chiffres et limites détaillés dans docs/audit.md et "
        "reports/final_summary.md : validation pharmacien des 14 conflits "
        "en attente, synthèse libre via LLM seulement avec clé API, "
        "249 tests automatisés au vert."
    )
    columns = [
        column
        for column in (
            "id", "category", "question", "expected_behavior",
            "checker_verdict", "answer_blocked", "conflict_ids",
            "manual_notes",
        )
        if column in frame.columns
    ]
    if columns:
        st.dataframe(frame[columns], use_container_width=True, hide_index=True)


def _render_evaluation(st) -> None:
    """Run the 30-question test set in one click and expose a CSV."""
    import pandas as pd

    from src.normalize.units import norm_name
    from src.reconcile.curated_conflicts import find_conflicts_for_question

    questions_path = PROJECT_ROOT / "tests" / "test_questions.json"
    with st.expander("Évaluation reproductible — 30 questions", expanded=False):
        st.caption(
            "Relance le jeu de test local, vérifie la couverture des valeurs "
            "attendues et produit un CSV téléchargeable. Les réponses peuvent "
            "provenir du cache LLM ; le nombre d'appels Groq réels est affiché "
            "dans la trace de chaque réponse."
        )
        if not questions_path.is_file():
            st.error(f"Jeu de test introuvable : {questions_path}")
            return

        payload = json.loads(questions_path.read_text(encoding="utf-8"))
        questions = payload.get("questions", [])
        mode = st.selectbox(
            "Méthode de recherche pour l'évaluation",
            options=["bm25", "semantic", "hybrid"],
            index=0,
            key="evaluation_search_mode",
        )
        if st.button(
            f"Lancer les {len(questions)} questions",
            key="run_thirty_question_evaluation",
            use_container_width=True,
        ):
            pipeline = load_pipeline()
            results: list[dict[str, object]] = []
            progress = st.progress(0.0)
            status = st.empty()
            for index, item in enumerate(questions):
                question = str(item.get("question", ""))
                status.caption(f"{index + 1}/{len(questions)} — {item.get('id', '')}")
                trace = pipeline.ExecutionTrace()
                started = time.perf_counter()
                answer = ""
                error = ""
                try:
                    answer = pipeline.answer_question(
                        question,
                        mode=mode,
                        trace=trace,
                    )
                except Exception as exc:  # keep the remaining questions running
                    error = f"{type(exc).__name__}: {exc}"
                elapsed = time.perf_counter() - started
                expected_values = [
                    str(value)
                    for value in item.get("expected_values", [])
                    if str(value).strip()
                ]
                normalized_answer = norm_name(answer)
                missing = [
                    value
                    for value in expected_values
                    if norm_name(value) not in normalized_answer
                ]
                coverage = (
                    1.0
                    if not expected_values
                    else 1.0 - (len(missing) / len(expected_values))
                )
                citation_report = trace.citation_report or {}
                conflict_ids = [
                    str(conflict["conflict_id"])
                    for conflict in find_conflicts_for_question(question)
                ]
                results.append(
                    {
                        "id": item.get("id", ""),
                        "category": item.get("category", ""),
                        "question": question,
                        "expected_behavior": item.get("expected_behavior", ""),
                        "answer": answer,
                        "answer_chars": len(answer),
                        "elapsed_s": round(elapsed, 3),
                        "expected_value_coverage": round(coverage, 3),
                        "missing_expected_values": "; ".join(missing),
                        "verified_citations": len(
                            citation_report.get("verified", [])
                        ),
                        "answer_blocked": bool(
                            citation_report.get("answer_blocked", False)
                        ),
                        "llm_error": str(trace.llm_error or ""),
                        "run_error": error,
                        "conflict_ids": ", ".join(conflict_ids),
                    }
                )
                progress.progress((index + 1) / max(1, len(questions)))
            status.caption("Évaluation terminée.")
            st.session_state["dawacheck_eval_results"] = results

        results = st.session_state.get("dawacheck_eval_results")
        if not results:
            _render_new_questions_results(st)
            return
        frame = pd.DataFrame(results)
        answered = int((frame["answer_chars"] > 0).sum())
        blocked = int(frame["answer_blocked"].sum())
        errors = int((frame["run_error"].str.len() > 0).sum())
        st.markdown(
            f"**{answered}/{len(frame)} réponses non vides · "
            f"{blocked} bloquées par la vérification des citations · "
            f"{errors} erreurs d'exécution · couverture moyenne des valeurs : "
            f"{frame['expected_value_coverage'].mean():.1%}**"
        )
        columns = [
            "id",
            "category",
            "question",
            "expected_value_coverage",
            "missing_expected_values",
            "verified_citations",
            "answer_blocked",
            "elapsed_s",
            "llm_error",
            "run_error",
            "conflict_ids",
        ]
        st.dataframe(frame[columns], use_container_width=True, hide_index=True)
        with st.expander("Réponses complètes"):
            for row in results:
                st.markdown(f"**{row['id']} — {row['question']}**")
                st.text(row["answer"] or row["run_error"])
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
        st.download_button(
            "Télécharger le CSV d'évaluation",
            data=buffer.getvalue().encode("utf-8-sig"),
            file_name="evaluation_30_questions.csv",
            mime="text/csv",
            use_container_width=True,
        )
        _render_new_questions_results(st)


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

    stored_qa = st.session_state.get("last_qa")
    if stored_qa:
        _display_answer(
            st,
            stored_qa["question"],
            stored_qa["answer"],
            stored_qa["trace"],
        )

    _render_evaluation(st)

    st.caption(
        "Développement assisté par IA (vibe coding) déclaré : une partie du "
        "code, des tests et de la documentation a été produite avec "
        "l'aide d'un modèle de langage, puis vérifiée par les tests du "
        "projet (249 tests) et par relecture des passages sources cités."
    )


if __name__ == "__main__":
    main()
