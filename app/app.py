"""Streamlit entry point for DawaCheck (interface layer only).

NOTE — AI-ASSISTED ("VIBE CODING"): this interface was refactored with the
help of an AI assistant. It only re-presents what the existing backend already
returns (``src.search.rag_pipeline``, ``src.reconcile.curated_conflicts``,
``src.llm``, ``src.tools.dose_checker`` and the files under ``data/``,
``reports/`` and ``tests/``). No retrieval, reasoning, verification or
evaluation logic lives here; review the code before relying on it.

SCOPE: DawaCheck is a local-first documentary search and verification tool.
It never diagnoses, prescribes or gives personalised medical advice.
"""

from __future__ import annotations

import csv
import hashlib
import html
import inspect
import io
import json
import re
import sys
import time
import unicodedata
from datetime import datetime
from functools import lru_cache
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

SEARCH_MODES = {
    "bm25": "BM25 (mots-clés)",
    "semantic": "Sémantique (vecteurs)",
    "hybrid": "Hybride (BM25 + vecteurs)",
}

INTERACTION_LEVELS = {
    "CI": "Contre-indication",
    "AD": "Association déconseillée",
    "PE": "Précaution d'emploi",
    "APEC": "À prendre en compte",
}

# rank -> (label, filled segments out of 5). Same ordering as
# src/source_policy.py (nomenclature > ANPP > ANSM/BDPM > DailyMed > DzairPharma).
AUTHORITY_BY_RANK = {
    1: "Nomenclature nationale",
    2: "RCP / notice ANPP",
    3: "Référence institutionnelle (ANSM / BDPM)",
    4: "Notice étrangère (DailyMed)",
    5: "Site professionnel non officiel",
}
PROVENANCE_SOURCE_RANK = {
    "miph": 1,
    "anpp": 2,
    "ansm": 3,
    "base de données publique": 3,
    "dailymed": 4,
    "dzair-pharma": 5,
}

DISCLAIMER = (
    "Outil de recherche documentaire et de vérification de sources, en local. "
    "Il ne pose aucun diagnostic, ne prescrit rien et ne remplace ni un médecin, "
    "ni un pharmacien, ni la notice officielle."
)
AI_NOTE = (
    "Interface réalisée avec l'assistance d'une IA (« vibe coding ») : "
    "relire et valider avant tout usage en situation réelle."
)


# --------------------------------------------------------------------------
# Generic helpers
# --------------------------------------------------------------------------
def load_pipeline():
    """Load the local retrieval pipeline."""
    from src.search import rag_pipeline

    return rag_pipeline


def _stretch(function) -> dict[str, object]:
    """Full-width keyword that works across Streamlit versions."""
    import streamlit as st

    parameters = inspect.signature(function).parameters
    try:
        major, minor = (int(part) for part in st.__version__.split(".")[:2])
    except ValueError:
        major, minor = 0, 0
    if "width" in parameters and (major, minor) >= (1, 50):
        return {"width": "stretch"}
    if "use_container_width" in parameters:
        return {"use_container_width": True}
    return {}


def _e(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _e_br(value: object) -> str:
    return _e(value).replace("\r\n", "\n").replace("\n", "<br>")


def _html(st, markup: str) -> None:
    """Render trusted HTML (all dynamic values must already be escaped).

    Lines are joined so Markdown never treats indented HTML as a code block.
    """
    compact = " ".join(line.strip() for line in markup.splitlines() if line.strip())
    st.markdown(compact, unsafe_allow_html=True)


def _safe_url(url: str) -> str:
    url = (url or "").strip()
    return url if url.lower().startswith(("http://", "https://")) else ""


def _norm_file(name: str) -> str:
    text = unicodedata.normalize("NFKC", str(name))
    return re.sub(r"\s+", " ", text).strip().casefold()


@lru_cache(maxsize=1)
def _provenance_index() -> dict[str, dict[str, str]]:
    """Read data/provenance.csv (existing file, read-only) keyed by text file name."""
    path = PROJECT_ROOT / "data" / "provenance.csv"
    index: dict[str, dict[str, str]] = {}
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                text_path = row.get("text_path") or ""
                if text_path:
                    index[_norm_file(Path(text_path).name)] = row
    except (OSError, UnicodeError):
        return {}
    return index


def _source_meta(document) -> dict[str, object]:
    """Authority rank, label and dates for a retrieved passage."""
    row = _provenance_index().get(_norm_file(getattr(document, "title", "")), {})
    rank = PROVENANCE_SOURCE_RANK.get((row.get("source") or "").casefold())
    if rank is None:
        try:
            from src.source_policy import source_priority

            guess = source_priority(
                f"{getattr(document, 'source', '')} {getattr(document, 'title', '')}"
            )
            rank = guess if guess in AUTHORITY_BY_RANK else None
        except Exception:  # the badge is informative only
            rank = None
    return {
        "rank": rank,
        "label": AUTHORITY_BY_RANK.get(rank, "Autorité non déterminée"),
        "source": row.get("source", ""),
        "collected_on": row.get("collected_on", ""),
        "published_on": row.get("published_on", ""),
        "version": row.get("source_version", ""),
        "url": row.get("url", ""),
    }


def _authority_meter(rank: int | None) -> str:
    filled = 0 if rank is None else 6 - rank
    cells = "".join(
        f'<i class="{"on" if index < filled else ""}"></i>' for index in range(5)
    )
    return f'<span class="dc-meter" aria-hidden="true">{cells}</span>'


def _chip(text: str, tone: str = "neutral") -> str:
    return f'<span class="dc-chip dc-{tone}">{_e(text)}</span>'


def _fr_date(value: str) -> str:
    """Show a stored date (MM/DD/YYYY or ISO) as DD/MM/YYYY; display only."""
    for pattern in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), pattern).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return value


def _file_key(name: str) -> str:
    return _norm_file(Path(str(name)).name)


def _anchor(name: str) -> str:
    return "src-" + hashlib.sha1(_file_key(name).encode("utf-8")).hexdigest()[:10]


def _format_answer_html(answer: str, documents=()) -> str:
    """Escape the answer; with documents, turn [file.txt] into numbered links."""
    numbers: dict[str, int] = {}
    for document in documents:
        numbers.setdefault(_file_key(document.title), len(numbers) + 1)

    def badge(match):
        name = html.unescape(match.group(1))
        number = numbers.get(_file_key(name))
        if number is None:
            return match.group(0)
        return (f'<a class="dc-cite" href="#{_anchor(name)}" '
                f'title="{_e(name)}">{number}</a>')

    labels = (
        "Réponse courte|Explication|Sources et autorité|Confiance|Limites|"
        "Short answer|Explanation|Sources and authority|Confidence|Limits"
    )
    lines = []
    for line in answer.splitlines():
        escaped = _e(line)
        escaped = re.sub(r"^(\s*)[-*]\s+", r"\1• ", escaped)
        escaped = re.sub(
            rf"^(\s*)({labels})\s*:", r"\1<strong>\2</strong> :", escaped
        )
        escaped = re.sub(
            r"((?:collecte|publication|collected|published)\s*:\s*)([0-9/-]{8,10})",
            lambda m: m.group(1) + _fr_date(m.group(2)), escaped)
        if documents:
            escaped = re.sub(r"\[([^\]\[]+\.txt)\]", badge, escaped)
        lines.append(escaped)
    return "<br>".join(lines)


def _answer_body_html(answer: str, documents) -> str:
    """Short answer first and large; everything after it in quieter text."""
    formatted = _format_answer_html(answer, documents)
    parts = re.split(r"(?=<strong>(?:Explication|Explanation)</strong>)", formatted, maxsplit=1)
    if len(parts) != 2:
        return f'<div class="dc-answer">{formatted}</div>'
    lead = "<br>".join(line for line in parts[0].split("<br>")
                       if line.strip() and not line.startswith("Question"))
    return f'<div class="dc-lead">{lead}</div><div class="dc-more">{parts[1]}</div>'


# --------------------------------------------------------------------------
# Styles (light, clinical teal — DawaCheck deck palette)
# --------------------------------------------------------------------------
_DARK_CSS = """
<style>
:root{--dc-ink:#ECEEF0;--dc-muted:#A4ACB4;--dc-teal:#6FBFAE;--dc-teal-dark:#9AD3C6;--dc-mint:#333A42;
 --dc-mint-soft:#1F2328;--dc-paper:#121416;--dc-card:#1A1D21;--dc-line:#2F343B;--dc-slate:#C5CCD6;--dc-slate-bg:#22272E;
 --dc-amber:#F0CD78;--dc-amber-bg:#2C2616;--dc-red:#F0A6A6;--dc-red-bg:#321D1F;}
.stApp,[data-testid="stAppViewContainer"]{background:var(--dc-paper);}
.dc-b-abstain p{color:var(--dc-slate);}
input,textarea,[data-baseweb="input"],[data-baseweb="base-input"],[data-baseweb="textarea"],[data-baseweb="select"]>div,
[data-baseweb="popover"] ul,[data-baseweb="popover"] li,[data-testid="stExpander"] summary{
 background-color:var(--dc-card)!important;color:var(--dc-ink)!important;}
textarea::placeholder,input::placeholder{color:var(--dc-muted)!important;}
[data-testid="stWidgetLabel"] p,[data-testid="stAlert"] p,[data-testid="stCheckbox"] p,[data-testid="stRadio"] p{color:var(--dc-ink)!important;}
.stButton>button,[data-testid="stFormSubmitButton"]>button,.stDownloadButton>button{background:#0F6E5C;border-color:#0F6E5C;}
[data-baseweb="select"] div{background-color:var(--dc-card)!important;}
[data-baseweb="select"] svg{fill:var(--dc-ink);}
</style>
"""


def _apply_styles(st, dark: bool = False) -> None:
    st.markdown(
        """
<style>
:root{
  --dc-ink:#10231F; --dc-muted:#3F524D; --dc-teal:#0F6E5C; --dc-teal-dark:#0B5446;
  --dc-mint:#D7E9E3; --dc-mint-soft:#EAF3F0; --dc-paper:#F7F8F5; --dc-card:#FFFFFF;
  --dc-line:#D5DEDA; --dc-slate:#475569; --dc-slate-bg:#EEF1F4;
  --dc-amber:#7A4F00; --dc-amber-bg:#FBF3DC; --dc-red:#8E2B2B; --dc-red-bg:#FBEAEA;
  --dc-sans:"Inter","Segoe UI",system-ui,-apple-system,Roboto,sans-serif;
  --dc-serif:"Instrument Serif","Iowan Old Style",Georgia,serif;
}
[data-testid="stAppViewContainer"]{background:var(--dc-paper);color:var(--dc-ink);font-family:var(--dc-sans);}
[data-testid="stHeader"]{background:transparent;}
.stAppDeployButton{display:none;}
.block-container{max-width:1120px;padding:2rem 1.5rem 4rem;}
h1,h2,h3,h4{font-family:var(--dc-serif);font-weight:400;color:var(--dc-ink);letter-spacing:-0.01em;}
h3{font-size:1.5rem;margin-top:.4rem;}
p,li,label,[data-testid="stMarkdownContainer"]{color:var(--dc-ink);}
[data-testid="stCaptionContainer"] p{color:var(--dc-muted);}
a{color:var(--dc-teal);}

/* header */
.dc-top{display:flex;align-items:flex-end;justify-content:space-between;gap:1rem;flex-wrap:wrap;
  padding-bottom:1rem;border-bottom:1px solid var(--dc-line);margin-bottom:.9rem;}
.dc-brand{display:flex;align-items:center;gap:.8rem;}
.dc-logo{width:2.6rem;height:2.6rem;border-radius:.7rem;background:var(--dc-teal);color:#fff;
  display:grid;place-items:center;font-size:1.5rem;line-height:1;}
.dc-top .dc-title{font-family:var(--dc-serif);font-size:2.4rem;line-height:1;margin:0;color:var(--dc-ink);}
.dc-top .dc-sub{color:var(--dc-muted);font-size:.92rem;margin:.25rem 0 0;}
.dc-badge-local{font-size:.82rem;color:var(--dc-teal-dark);background:var(--dc-mint);
  border-radius:999px;padding:.3rem .8rem;font-weight:600;}
.dc-disclaimer{background:var(--dc-mint-soft);border:1px solid var(--dc-mint);border-left:4px solid var(--dc-teal);
  border-radius:.6rem;padding:.65rem .9rem;font-size:.9rem;color:var(--dc-ink);margin-bottom:1rem;}

/* tabs */
[data-baseweb="tab-list"]{gap:.25rem;border-bottom:1px solid var(--dc-line);flex-wrap:wrap;}
[data-baseweb="tab"]{height:auto;padding:.55rem .9rem;color:var(--dc-muted);font-weight:500;border-radius:.5rem .5rem 0 0;}
[data-baseweb="tab"][aria-selected="true"]{color:var(--dc-teal-dark);font-weight:650;}
[data-baseweb="tab-highlight"]{background:var(--dc-teal);height:3px;}

/* inputs & buttons */
[data-testid="stTextInput"] input,[data-testid="stTextArea"] textarea,
[data-testid="stNumberInput"] input{background:var(--dc-card);border:1px solid var(--dc-line);border-radius:.6rem;color:var(--dc-ink);}
[data-testid="stTextInput"] input:focus,[data-testid="stTextArea"] textarea:focus{border-color:var(--dc-teal);box-shadow:0 0 0 1px var(--dc-teal);}
[data-baseweb="select"]>div{background:var(--dc-card);border-color:var(--dc-line);border-radius:.6rem;}
.stButton>button,[data-testid="stFormSubmitButton"]>button,.stDownloadButton>button{
  min-height:2.7rem;border-radius:.6rem;border:1px solid var(--dc-teal);background:var(--dc-teal);color:#fff;font-weight:600;}
.stButton>button:hover,[data-testid="stFormSubmitButton"]>button:hover,.stDownloadButton>button:hover{
  background:var(--dc-teal-dark);border-color:var(--dc-teal-dark);color:#fff;}
.stButton>button p,[data-testid="stFormSubmitButton"]>button p,.stDownloadButton>button p{color:#fff!important;}
.stButton>button:focus-visible,[data-testid="stFormSubmitButton"]>button:focus-visible{outline:3px solid var(--dc-mint);outline-offset:2px;}
[data-testid="stForm"]{background:var(--dc-card);border:1px solid var(--dc-line);border-radius:.9rem;padding:1.1rem;}
[data-testid="stExpander"]{background:var(--dc-card);border:1px solid var(--dc-line);border-radius:.7rem;}

/* cards */
.dc-card{background:var(--dc-card);border:1px solid var(--dc-line);border-radius:.8rem;padding:1rem 1.15rem;margin:.6rem 0;}
.dc-card h4{margin:0 0 .35rem;font-size:1.25rem;}
.dc-answer{font-size:1.02rem;line-height:1.65;}
.dc-answer strong{color:var(--dc-teal-dark);}
.dc-h{font-family:var(--dc-serif);font-size:1.45rem;margin:1.4rem 0 .2rem;color:var(--dc-ink);}
.dc-help{color:var(--dc-muted);font-size:.9rem;margin:0 0 .6rem;}

/* outcome banners */
.dc-banner{border-radius:.8rem;padding:.9rem 1.1rem;margin:.4rem 0 .6rem;border:1px solid;}
.dc-banner b{display:block;font-size:1.02rem;margin-bottom:.15rem;}
.dc-banner p{margin:0;font-size:.93rem;}
.dc-b-ok{background:var(--dc-mint-soft);border-color:var(--dc-mint);color:var(--dc-teal-dark);}
.dc-b-warn{background:var(--dc-amber-bg);border-color:#EBD79B;color:var(--dc-amber);}
.dc-b-abstain{background:var(--dc-slate-bg);border-color:#CBD3DC;color:var(--dc-slate);border-left:5px solid var(--dc-slate);}
.dc-b-abstain p{color:#2D3A4A;}

/* chips */
.dc-chips{display:flex;flex-wrap:wrap;gap:.4rem;margin:.35rem 0;}
.dc-chip{display:inline-block;font-size:.8rem;padding:.18rem .6rem;border-radius:999px;border:1px solid var(--dc-line);background:var(--dc-card);color:var(--dc-muted);}
.dc-ok{background:var(--dc-mint-soft);border-color:var(--dc-mint);color:var(--dc-teal-dark);}
.dc-warn{background:var(--dc-amber-bg);border-color:#EBD79B;color:var(--dc-amber);}
.dc-bad{background:var(--dc-red-bg);border-color:#EBC0C0;color:var(--dc-red);}
.dc-neutral{background:var(--dc-slate-bg);border-color:#CBD3DC;color:var(--dc-slate);}

/* authority meter */
.dc-meter{display:inline-flex;gap:2px;vertical-align:middle;margin-right:.4rem;}
.dc-meter i{width:.5rem;height:.9rem;border-radius:2px;background:var(--dc-line);display:inline-block;}
.dc-meter i.on{background:var(--dc-teal);}

/* source cards */
.dc-src{background:var(--dc-card);border:1px solid var(--dc-line);border-radius:.8rem;margin:.5rem 0;padding:.8rem 1rem;}
.dc-src-head{display:flex;justify-content:space-between;gap:.8rem;flex-wrap:wrap;align-items:baseline;}
.dc-src-title{font-weight:650;word-break:break-word;}
.dc-src-meta{color:var(--dc-muted);font-size:.85rem;margin:.2rem 0 .1rem;}
.dc-src details{margin-top:.45rem;}
.dc-src summary{cursor:pointer;color:var(--dc-teal-dark);font-weight:600;font-size:.9rem;}
.dc-passage{background:var(--dc-paper);border:1px solid var(--dc-line);border-radius:.5rem;padding:.7rem .85rem;
  margin-top:.45rem;font-size:.88rem;line-height:1.55;max-height:22rem;overflow:auto;word-break:break-word;}

/* trace */
.dc-steps{list-style:none;margin:.4rem 0;padding:0 0 0 .2rem;border-left:2px solid var(--dc-mint);}
.dc-steps li{position:relative;padding:.25rem 0 .25rem 1.1rem;font-size:.92rem;}
.dc-steps li::before{content:"";position:absolute;left:-.42rem;top:.7rem;width:.62rem;height:.62rem;border-radius:50%;background:var(--dc-teal);border:2px solid var(--dc-paper);}
.dc-path{display:flex;flex-wrap:wrap;align-items:center;gap:.3rem;margin:.4rem 0;}
.dc-node{background:var(--dc-mint-soft);border:1px solid var(--dc-mint);border-radius:.45rem;padding:.15rem .55rem;font-size:.88rem;color:var(--dc-teal-dark);font-weight:600;}
.dc-arrow{color:var(--dc-muted);}
.dc-triple{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.8rem;background:var(--dc-paper);border:1px solid var(--dc-line);border-radius:.4rem;padding:.3rem .5rem;margin:.25rem 0;word-break:break-word;}

/* conflicts / compare */
.dc-vs{display:grid;grid-template-columns:1fr 1fr;gap:.8rem;}
.dc-side{background:var(--dc-card);border:1px solid var(--dc-line);border-radius:.8rem;padding:.9rem 1rem;}
.dc-side.kept{border-color:var(--dc-teal);box-shadow:inset 4px 0 0 var(--dc-teal);}
.dc-side.flag{border-color:#EBD79B;box-shadow:inset 4px 0 0 #D9A400;}
.dc-side.alone{border-color:#CBD3DC;box-shadow:inset 4px 0 0 var(--dc-slate);}
.dc-side h4{margin:0 0 .3rem;font-size:1.15rem;}

/* metrics */
.dc-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:.7rem;margin:.6rem 0;}
.dc-metric{background:var(--dc-card);border:1px solid var(--dc-line);border-radius:.8rem;padding:.75rem .9rem;}
.dc-metric b{display:block;font-family:var(--dc-serif);font-size:2rem;font-weight:400;line-height:1.1;color:var(--dc-teal-dark);}
.dc-metric span{color:var(--dc-muted);font-size:.85rem;}
.dc-limits{margin:.4rem 0;padding-left:1.1rem;}
.dc-limits li{margin:.3rem 0;font-size:.93rem;}
.dc-foot{margin-top:2.2rem;padding-top:.9rem;border-top:1px solid var(--dc-line);color:var(--dc-muted);font-size:.84rem;}

@media (max-width:720px){
  .block-container{padding:1rem .8rem 3rem;}
  .dc-vs{grid-template-columns:1fr;}
  .dc-top .dc-title{font-size:1.9rem;}
}
/* modern finish */
.block-container{padding-top:2.2rem;}
.dc-top{padding:.8rem 1.1rem;margin-bottom:.5rem;}
.dc-disclaimer{padding:.45rem .9rem;font-size:.84rem;margin-bottom:.4rem;}
.dc-cite{display:inline-block;min-width:1.35rem;text-align:center;border-radius:999px;background:#0F6E5C;
  color:#fff!important;font-size:.75rem;font-weight:700;text-decoration:none!important;margin:0 .1rem;padding:0 .3rem;}
.dc-src{scroll-margin-top:5rem;}
.dc-src:target{border-color:var(--dc-teal);box-shadow:0 0 0 3px rgba(42,165,141,.45);}
.dc-lead{font-size:1.25rem;line-height:1.6;margin-bottom:.8rem;}
.dc-more{font-size:.92rem;line-height:1.6;color:var(--dc-muted);border-top:1px solid var(--dc-line);padding-top:.7rem;}
[data-testid="stAppViewContainer"]{background-image:radial-gradient(60rem 30rem at 85% -10%,rgba(63,182,160,.14),transparent 70%),
  radial-gradient(45rem 25rem at 0% 0%,rgba(99,132,255,.09),transparent 70%);}
.dc-top{border:1px solid var(--dc-line);border-radius:22px;padding:1.4rem 1.5rem;background:var(--dc-card);
  box-shadow:0 10px 30px rgba(16,35,31,.08);}
.dc-logo{width:3.2rem;height:3.2rem;border-radius:1rem;background:linear-gradient(135deg,#0F6E5C,#2AA58D);
  box-shadow:0 8px 20px rgba(42,165,141,.35);}
.dc-disclaimer{border-left-width:1px;border-radius:14px;}
[role="tablist"]{gap:.3rem;background:var(--dc-card);border:1px solid var(--dc-line)!important;border-radius:999px;
  padding:.3rem;width:fit-content;max-width:100%;flex-wrap:wrap;}
[role="tab"]{height:auto;border-radius:999px!important;padding:.45rem 1rem!important;border:0!important;}
[role="tab"][aria-selected="true"]{background:#0F6E5C!important;}
[role="tab"][aria-selected="true"] p{color:#fff!important;}
[data-baseweb="tab-highlight"],[data-baseweb="tab-border"]{display:none;}
[data-testid="stForm"],.dc-card,.dc-src,.dc-side,.dc-metric,[data-testid="stExpander"]{border-radius:20px;
  box-shadow:0 10px 30px rgba(16,35,31,.07);}
[data-testid="stTextArea"] textarea,[data-testid="stTextInput"] input{border-radius:14px;}
[data-testid="stFormSubmitButton"]>button{border-radius:999px;border:0;
  background-image:linear-gradient(90deg,#0F6E5C,#22977F)!important;}
@media (max-width:720px){[role="tablist"]{border-radius:18px;}}

/* animations (switched off below for reduced-motion users) */
@keyframes dc-rise{from{opacity:0;transform:translateY(12px);}to{opacity:1;transform:none;}}
@keyframes dc-spin{from{transform:rotate(-315deg) scale(.4);}to{transform:rotate(45deg) scale(1);}}
@keyframes dc-bob{0%,100%{translate:0 0;}50%{translate:0 -3px;}}
.dc-top,.dc-disclaimer{animation:dc-rise .5s ease-out both;}
.dc-disclaimer{animation-delay:.1s;}
.dc-capsule{animation:dc-spin .9s cubic-bezier(.2,.8,.3,1.2) both,dc-bob 3s ease-in-out 1s infinite;}
.dc-banner,.dc-card,.dc-src,.dc-side,.dc-metric,[data-testid="stForm"]{animation:dc-rise .45s ease-out both;}
.dc-steps li{animation:dc-rise .4s ease-out both;}
.dc-steps li:nth-child(2){animation-delay:.08s;}
.dc-steps li:nth-child(3){animation-delay:.16s;}
.dc-steps li:nth-child(4){animation-delay:.24s;}
.dc-steps li:nth-child(n+5){animation-delay:.32s;}
.stButton>button,[data-testid="stFormSubmitButton"]>button,.dc-src,.dc-metric{transition:translate .2s,box-shadow .2s,border-color .2s,background-color .2s;}
.stButton>button:hover,[data-testid="stFormSubmitButton"]>button:hover,.dc-src:hover,.dc-metric:hover{translate:0 -2px;box-shadow:0 6px 18px rgba(15,110,92,.22);}
.stButton>button:active,[data-testid="stFormSubmitButton"]>button:active{translate:0 0;}
.st-key-theme_button button span{transition:rotate .4s;}
.st-key-theme_button button:hover span{rotate:40deg;}
[data-testid="stAppViewContainer"]{transition:background-color .35s;}
@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important;}}
.dc-logo{background:#0F6E5C;}
.st-key-theme_button{display:flex;align-items:flex-end;}
.st-key-theme_button button{width:2.7rem;border-radius:50%!important;background:var(--dc-card)!important;
  border:1px solid var(--dc-line)!important;color:var(--dc-ink)!important;}
.st-key-theme_button button:hover{border-color:var(--dc-teal)!important;}
.dc-capsule{width:.8rem;height:1.6rem;border-radius:999px;transform:rotate(45deg);
  background:linear-gradient(#fff 50%,#7FD6BE 50%);}
</style>
        """,
        unsafe_allow_html=True,
    )
    if dark:
        st.markdown(_DARK_CSS, unsafe_allow_html=True)


# --------------------------------------------------------------------------
# Outcome classification (reads existing trace/answer only)
# --------------------------------------------------------------------------
def _classify_outcome(answer: str, trace) -> tuple[str, str, str, str]:
    """Return (kind, tone, title, text) describing how the system ended."""
    steps = " ".join(trace.steps).casefold()
    text = answer.strip().casefold()
    guidance = (
        "Le système ne devine pas et n'invente aucune information. Pour toute "
        "décision concernant un patient ou un traitement, consultez un médecin "
        "ou un pharmacien."
    )
    if "request refused: outside" in steps:
        return ("abstain", "abstain", "Question hors périmètre — abstention",
                "Cette question sort du domaine des informations pharmaceutiques "
                "locales. " + guidance)
    if "request refused: personal" in steps:
        return ("abstain", "abstain",
                "Conseil personnalisé — abstention",
                "Choisir ou confirmer un médicament pour une personne relève "
                "d'un avis médical. " + guidance)
    ambiguous_prefixes = (
        "je n'ai pas pu identifier", "i could not identify", "تعذر تحديد",
    )
    if text.startswith(ambiguous_prefixes) or any(
        result.status == "unknown_medicine" for result in trace.rule_answers
    ):
        return ("abstain", "abstain",
                "Médicament non identifié avec certitude — abstention",
                "Le nom est inconnu ou ambigu : le système ne tranche pas en "
                "silence. Précisez la DCI ou la marque. " + guidance)
    if text.startswith(("je ne trouve pas cette information",
                        "i couldn't find", "لم أجد")):
        return ("abstain", "abstain",
                "Information absente des sources locales — abstention",
                "Aucun passage du corpus local ne permet de répondre. " + guidance)
    report = trace.citation_report or {}
    if report.get("answer_blocked") or report.get("ungrounded_flagged"):
        return ("blocked", "warn",
                "Contrôle des citations : affirmations non étayées bloquées",
                "Seul ce qui est vérifié dans les sources est conservé. "
                "Relisez les passages cités avant tout usage.")
    statuses = {result.status for result in trace.rule_answers}
    if "not_found_in_sources" in statuses and "found" not in statuses:
        return ("notfound", "warn", "Aucune relation documentée trouvée",
                "Aucune relation n'a été trouvée dans le graphe local. Cela ne "
                "signifie pas que l'association est sans risque : vérifiez les "
                "sources officielles ou demandez à un pharmacien.")
    return ("answered", "ok", "Réponse issue des sources locales",
            "Vérifiez chaque information dans le passage exact cité "
            "ci-dessous : le contrôle est automatique, pas clinique.")


def _banner(st, tone: str, title: str, text: str) -> None:
    _html(st, f'<div class="dc-banner dc-b-{tone}"><b>{_e(title)}</b>'
              f'<p>{_e(text)}</p></div>')


def _verification_chips(trace) -> str:
    report = trace.citation_report or {}
    chips: list[str] = []
    if not report:
        chips.append(_chip("Pas de rapport de citation pour cette réponse", "neutral"))
    else:
        verified = len(report.get("verified", []) or [])
        unsupported = len(report.get("unsupported", []) or [])
        removed = len(report.get("unsupported_citations_removed", []) or [])
        chips.append(_chip(f"{verified} citation(s) vérifiée(s)",
                           "ok" if verified else "neutral"))
        if unsupported or removed:
            chips.append(_chip(f"{unsupported + removed} citation(s) non étayée(s) retirée(s)", "warn"))
        if report.get("ungrounded_flagged"):
            chips.append(_chip("Affirmations non vérifiées bloquées", "bad"))
        if report.get("answer_blocked"):
            chips.append(_chip("Réponse modèle bloquée", "bad"))
        elif verified:
            chips.append(_chip("Chiffres et citations contrôlés", "ok"))
        graph_report = report.get("graph_verification")
        if graph_report:
            chips.append(_chip("Résultats du graphe vérifiés", "ok"))
    if trace.llm_error:
        chips.append(_chip("LLM indisponible : repli local", "warn"))
    return '<div class="dc-chips">' + "".join(chips) + "</div>"


# --------------------------------------------------------------------------
# Sources, conflicts
# --------------------------------------------------------------------------
def _unique_documents(documents) -> list:
    seen: set[tuple[str, str]] = set()
    unique = []
    for document in documents:
        key = (document.title, document.content[:200])
        if key not in seen:
            seen.add(key)
            unique.append(document)
    return unique


def _source_card_html(document, rank_label: str = "", anchor: str = "") -> str:
    meta = _source_meta(document)
    url = _safe_url(getattr(document, "official_url", "") or meta["url"])
    link = (f'<a href="{_e(url)}" target="_blank" rel="noopener noreferrer">'
            "Page d'origine</a>") if url else ""
    details = []
    if meta["source"]:
        details.append(_e(meta["source"]))
    if meta["collected_on"]:
        details.append(f"collecté le {_e(_fr_date(meta['collected_on']))}")
    if meta["published_on"]:
        details.append(f"publié le {_e(_fr_date(meta['published_on']))}")
    if meta["version"]:
        details.append(f"version : {_e(meta['version'])}")
    if not details:
        details.append("métadonnées de provenance non trouvées dans data/provenance.csv")
    head_right = f"{_authority_meter(meta['rank'])}{_e(meta['label'])}"
    return (
        f'<div class="dc-src" id="{anchor}"><div class="dc-src-head">'
        f'<span class="dc-src-title">{_e(rank_label)}{_e(document.title)}</span>'
        f'<span class="dc-help" style="margin:0">{head_right}</span></div>'
        f'<div class="dc-src-meta">{" · ".join(details)}'
        f'{" · " + link if link else ""}</div>'
        f'<details><summary>Passage exact ({len(document.content)} caractères)</summary>'
        f'<div class="dc-passage">{_e_br(document.content)}</div></details></div>'
    )


def _render_sources(st, trace) -> None:
    documents = _unique_documents(trace.retrieved_documents)
    _html(st, '<div class="dc-h">Sources citées</div>')
    if not documents:
        _html(st, '<p class="dc-help">Aucun passage local n\'a été utilisé pour cette réponse.</p>')
        return
    _html(st, '<p class="dc-help">Autorité : plus la jauge est remplie, plus la source '
              'est prioritaire (nomenclature nationale, ANPP, ANSM/BDPM, DailyMed, '
              'DzairPharma). Dépliez un passage pour lire le texte exact.</p>')
    for number, document in enumerate(documents, start=1):
        _html(st, _source_card_html(document, rank_label=f"{number}. ",
                                    anchor=_anchor(document.title)))


def _conflict_side(side_html_class: str, heading: str, conflict: dict, side: str) -> str:
    return (
        f'<div class="dc-side {side_html_class}"><h4>{_e(heading)}</h4>'
        f'<div class="dc-src-meta">{_e(conflict[f"source_{side}_value"])} · '
        f'{_e(Path(conflict[f"source_{side}_file"]).name)} '
        f'({_e(conflict[f"source_{side}_locator"])})</div>'
        f'<div class="dc-passage">{_e_br(conflict[f"source_{side}_passage"])}</div></div>'
    )


def _render_source_conflicts(st, question: str) -> None:
    """Show annotated disagreements and the source that was retained."""
    from src.reconcile.curated_conflicts import find_conflicts_for_question

    conflicts = find_conflicts_for_question(question)
    if not conflicts:
        return
    _html(st, '<div class="dc-h">Désaccords entre sources</div>')
    _html(st, '<p class="dc-help">Le système affiche le désaccord, retient la source la '
              'plus fiable et signale l\'autre valeur. Priorité : nomenclature nationale, '
              'RCP ANPP, ANSM/BDPM, DailyMed, puis DzairPharma. Annotations produites '
              'avec l\'aide d\'une IA, en attente de validation par un pharmacien.</p>')
    for conflict in conflicts:
        tone = "warn" if conflict["same_scope"] == "yes" else "neutral"
        chips = (
            '<div class="dc-chips">'
            + _chip(f"Médicament : {conflict['dci']}")
            + _chip(f"Type : {conflict['kind']}")
            + _chip(f"Périmètre comparable : {conflict['same_scope']}", tone)
            + _chip("Validation pharmacien en attente", "warn")
            + "</div>"
        )
        parts = [f'<div class="dc-card"><h4>{_e(conflict["conflict_id"])} — '
                 f'{_e(conflict["topic"])}</h4>{chips}']
        if conflict["selected_source"] in {"a", "b"}:
            side = conflict["selected_source"]
            other = "b" if side == "a" else "a"
            parts.append(
                '<div class="dc-vs">'
                + _conflict_side(
                    "kept",
                    f"Retenu : {conflict[f'source_{side}']} "
                    f"(priorité {conflict['selected_priority']})",
                    conflict, side)
                + _conflict_side(
                    "flag",
                    f"Signalé comme différent : {conflict[f'source_{other}']}",
                    conflict, other)
                + "</div>"
            )
        else:
            parts.append(
                '<div class="dc-vs">'
                + _conflict_side("flag", f"Valeur conservée : {conflict['source_a']}", conflict, "a")
                + _conflict_side("flag", f"Valeur conservée : {conflict['source_b']}", conflict, "b")
                + "</div>"
            )
        parts.append(f'<p class="dc-help" style="margin-top:.6rem">Résolution : '
                     f'{_e(conflict["resolution"])}</p>')
        if conflict["notes"]:
            parts.append(f'<p class="dc-help">Note : {_e(conflict["notes"])}</p>')
        parts.append("</div>")
        _html(st, "".join(parts))


# --------------------------------------------------------------------------
# Model-alone comparison (existing behaviour, re-presented side by side)
# --------------------------------------------------------------------------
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


def _run_model_alone(st, question: str) -> None:
    """Ask the LLM the same question with NO local sources (existing call)."""
    from src.llm import MODEL, LLMUnavailableError, ask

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
        st.session_state["dawacheck_model_alone"] = {
            "question": question, "error": str(error)}
        return
    st.session_state["dawacheck_model_alone"] = {
        "question": question,
        "text": text,
        "check": _model_alone_citation_check(text),
        "model": MODEL,
        "usage": usage,
    }


def _render_model_alone_comparison(st, question: str, answer: str, trace) -> None:
    kind, tone, title, _ = _classify_outcome(answer, trace)
    _html(st, '<div class="dc-h">Comparaison avec le modèle seul</div>')
    _html(st, '<p class="dc-help">Même question posée au seul modèle de langage, sans aucune '
              'source locale. Sa réponse n\'est pas vérifiée : ne l\'utilisez pas comme '
              'source. DawaCheck, lui, ne cite que des passages exacts.</p>')
    if st.button("Interroger le modèle seul (sans sources)",
                 key="model_alone_comparison", **_stretch(st.button)):
        with st.spinner("Appel du modèle seul…"):
            _run_model_alone(st, question)
    stored = st.session_state.get("dawacheck_model_alone")
    if stored and stored.get("question") != question:
        stored = None

    left, right = st.columns(2)
    with left:
        _html(st, f'<div class="dc-side kept"><h4>DawaCheck — avec sources</h4>'
                  f'<div class="dc-chips">{_chip(title, tone if tone != "abstain" else "neutral")}</div>'
                  f'<div class="dc-answer">{_format_answer_html(answer)}</div>'
                  f'{_verification_chips(trace)}</div>')
    with right:
        if not stored:
            _html(st, '<div class="dc-side alone"><h4>Modèle seul — sans sources</h4>'
                      '<p class="dc-help">Cliquez sur le bouton ci-dessus pour afficher '
                      'la réponse du modèle seul à cette même question.</p></div>')
        elif stored.get("error"):
            _html(st, '<div class="dc-side alone"><h4>Modèle seul — indisponible</h4>'
                      f'<p class="dc-help">{_e(stored["error"])}. Sans clé API et sans réponse '
                      'en cache pour cette question, aucune comparaison n\'est possible ; '
                      'le système local a répondu à partir des sources.</p></div>')
        else:
            check = stored["check"]
            if check["unknown"]:
                verdict = _chip(
                    f"{len(check['existing'])}/{len(check['cited'])} citation(s) existent "
                    f"dans le corpus ; introuvables : {', '.join(check['unknown'])}", "bad")
            elif check["cited"]:
                verdict = _chip(
                    f"{len(check['existing'])}/{len(check['cited'])} fichier(s) cité(s) "
                    "existent (contenu non vérifié)", "warn")
            else:
                verdict = _chip("Aucune citation [fichier] : rien à vérifier localement", "neutral")
            _html(st, '<div class="dc-side alone"><h4>Modèle seul — sans sources</h4>'
                      f'<div class="dc-chips">{_chip("Non vérifié", "warn")}{verdict}</div>'
                      f'<div class="dc-answer">{_e_br(stored["text"])}</div>'
                      f'<p class="dc-help">Modèle : {_e(stored["model"])} · usage LLM : '
                      f'{_e(stored["usage"])}</p></div>')


# --------------------------------------------------------------------------
# Question / answer
# --------------------------------------------------------------------------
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
        "mode": mode,
        "agent_mode": agent_mode,
    }
    history = [item for item in st.session_state.get("dawacheck_history", [])
               if item["question"] != question]
    st.session_state["dawacheck_history"] = [st.session_state["last_qa"], *history][:5]


def _display_answer(st, question: str, answer: str, trace) -> None:
    """Answer view: outcome, sourced answer, verification, sources, conflicts."""
    kind, tone, title, text = _classify_outcome(answer, trace)
    _banner(st, tone, title, text)
    _html(st, f'<div class="dc-card"><div class="dc-help" style="margin-bottom:.3rem">'
              f'Question : {_e(question)}</div>'
              f'{_answer_body_html(answer, _unique_documents(trace.retrieved_documents) if kind != "abstain" else [])}'
              f'{"" if kind == "abstain" else _verification_chips(trace)}</div>')
    if trace.llm_error:
        st.warning(
            "Le LLM est indisponible : l'application a utilisé la recherche locale "
            "standard et les preuves vérifiées lorsque c'était possible. "
            "Voir la trace du raisonnement pour l'erreur du fournisseur."
        )
    if kind == "abstain":
        if trace.retrieved_documents:
            _html(st, '<p class="dc-help">Les passages consultés restent visibles '
                      'dans l\'onglet « Trace du raisonnement ».</p>')
    else:
        _render_sources(st, trace)
    _render_source_conflicts(st, question)


def _render_trace(st, question: str, answer: str, trace) -> None:
    """Execution trace: steps, tools, passages, graph paths, verification."""
    _html(st, f'<p class="dc-help">Question analysée : <b>{_e(question)}</b></p>')

    _html(st, '<div class="dc-h">Étapes du pipeline</div>')
    if trace.steps:
        items = "".join(f"<li>{_e(step)}</li>" for step in trace.steps)
        _html(st, f'<ol class="dc-steps">{items}</ol>')
    else:
        _html(st, '<p class="dc-help">Aucune étape enregistrée.</p>')

    if trace.tool_calls:
        _html(st, '<div class="dc-h">Appels d\'outils</div>')
        for call in trace.tool_calls:
            tone = "ok" if str(call.get("status")) == "success" else "warn"
            _html(st, f'<div class="dc-card"><h4>{_e(call["tool"])}</h4>'
                      f'<div class="dc-chips">{_chip("statut : " + str(call["status"]), tone)}</div>'
                      f'<div class="dc-src-meta">Entrée : {_e(call["input"])}</div>'
                      f'<div class="dc-src-meta">Sortie : {_e(call["output"])}</div></div>')

    _html(st, '<div class="dc-h">Passages récupérés</div>')
    _html(st, '<p class="dc-help">Classés dans l\'ordre de récupération. Le backend '
              'n\'expose pas de score de pertinence numérique : le rang est affiché à '
              'sa place.</p>')
    if trace.retrieved_documents:
        for rank, document in enumerate(trace.retrieved_documents, start=1):
            _html(st, _source_card_html(document, rank_label=f"#{rank} · "))
    else:
        _html(st, '<p class="dc-help">Aucun passage récupéré.</p>')

    _html(st, '<div class="dc-h">Règles et chemins dans le graphe de connaissances</div>')
    _html(st, '<p class="dc-help">Marque → substance active (DCI) → classe thérapeutique → '
              'interaction ou contre-indication documentée.</p>')
    if not trace.rule_answers:
        _html(st, '<p class="dc-help">Aucune règle du graphe n\'a été déclenchée pour cette question.</p>')
    for result in trace.rule_answers:
        tone = {"found": "ok", "not_found_in_sources": "warn"}.get(result.status, "neutral")
        _html(st, f'<div class="dc-card"><div class="dc-chips">{_chip(result.status, tone)}</div>'
                  f'<div>{_e(result.message)}</div></div>')
        if not result.findings:
            if result.status == "not_found_in_sources":
                _html(st, '<p class="dc-help">Aucune relation ni chemin correspondant dans le '
                          'graphe. Cela ne prouve pas l\'absence de risque.</p>')
            elif result.status == "unknown_medicine":
                _html(st, '<p class="dc-help">Parcours du graphe interrompu : le médicament '
                          'n\'a pas pu être résolu.</p>')
        for finding in result.findings:
            level = INTERACTION_LEVELS.get(finding.level, finding.level)
            chips = [_chip(finding.kind, "neutral")]
            if level:
                chips.append(_chip(f"Niveau : {level}", "warn"))
            if finding.class_level:
                chips.append(_chip("Niveau classe (non propre au produit)", "neutral"))
            if finding.authority_level:
                chips.append(_chip(f"Autorité : {finding.authority_level}", "ok"))
            path = ""
            if finding.path:
                nodes = '<span class="dc-arrow">→</span>'.join(
                    f'<span class="dc-node">{_e(node)}</span>' for node in finding.path)
                path = f'<div class="dc-path">{nodes}</div>'
            triples = "".join(
                f'<div class="dc-triple">({_e(t.subject)}, {_e(t.relation)}, '
                f'{_e(t.object)}) — {_e(t.source_file)}</div>' for t in finding.triples)
            _html(st, f'<div class="dc-card"><div class="dc-chips">{"".join(chips)}</div>'
                      f'{path}{triples}'
                      f'<details><summary>Passage de preuve · {_e(finding.source_file)}</summary>'
                      f'<div class="dc-passage">{_e_br(finding.passage)}</div></details></div>')

    from src.reconcile.curated_conflicts import find_conflicts_for_question

    conflicts = find_conflicts_for_question(question)
    _html(st, '<div class="dc-h">Versions et réconciliation des sources</div>')
    if conflicts:
        for conflict in conflicts:
            retained = (conflict[f"source_{conflict['selected_source']}"]
                        if conflict["selected_source"] in {"a", "b"} else "valeurs conservées")
            _html(st, f'<div class="dc-card"><b>{_e(conflict["conflict_id"])}</b> — '
                      f'{_e(conflict["topic"])}<div class="dc-src-meta">Source retenue : '
                      f'{_e(retained)} · {_e(conflict["resolution"])}</div></div>')
        _html(st, '<p class="dc-help">Le détail des deux passages figure dans l\'onglet '
                  '« Question & réponse ».</p>')
    else:
        _html(st, '<p class="dc-help">Aucun désaccord annoté pour cette question.</p>')

    _html(st, '<div class="dc-h">Modèle et vérification</div>')
    chips = _chip(f"Modèle : {trace.llm_model}", "neutral")
    if trace.llm_error:
        chips += _chip("Erreur LLM", "bad")
    _html(st, f'<div class="dc-chips">{chips}</div>{_verification_chips(trace)}')
    if trace.llm_error:
        st.error(str(trace.llm_error))
    if trace.llm_usage:
        with st.expander("Utilisation du LLM (appels / cache)"):
            st.json(trace.llm_usage)
    if trace.citation_report:
        with st.expander("Rapport brut de vérification des citations"):
            st.json(trace.citation_report)


# --------------------------------------------------------------------------
# Evaluation
# --------------------------------------------------------------------------
def _metrics_html(items: list[tuple[str, str]]) -> str:
    cells = "".join(f'<div class="dc-metric"><b>{_e(value)}</b><span>{_e(label)}</span></div>'
                    for value, label in items)
    return f'<div class="dc-metrics">{cells}</div>'


def _read_csv(path: Path):
    import pandas as pd

    if not path.is_file():
        return None, f"Fichier introuvable : {path.relative_to(PROJECT_ROOT)}"
    try:
        return pd.read_csv(path, dtype=str, encoding="utf-8-sig").fillna(""), ""
    except Exception as error:  # keep the page usable if a CSV is broken
        return None, f"Lecture impossible ({error}) : {path}"


def _render_new_questions_results(st) -> None:
    """Show the audit's new adversarial questions and their outcomes."""
    path = PROJECT_ROOT / "reports" / "new_manual_tests.csv"
    frame, error = _read_csv(path)
    _html(st, '<div class="dc-h">Questions neuves — audit adversarial</div>')
    if frame is None:
        st.caption(error)
        return
    total = len(frame)
    passed = int((frame.get("checker_verdict", "") == "PASS").sum())
    blocked = int((frame.get("answer_blocked", "") == "True").sum())
    flagged = (int((frame["conflict_ids"].str.strip() != "").sum())
               if "conflict_ids" in frame else 0)
    _html(st, _metrics_html([
        (str(total), "questions neuves"),
        (f"{passed}/{total}", "vérifications automatiques PASS"),
        (str(blocked), "réponses bloquées par le garde-fou"),
        (str(flagged), "avec désaccord de sources signalé"),
    ]))
    st.caption("Détails et réserves : docs/audit.md, docs/open_questions.md et "
               "reports/final_summary.md. « PASS » est un contrôle automatique, "
               "pas une validation clinique.")
    columns = [c for c in ("id", "category", "question", "expected_behavior",
                           "checker_verdict", "answer_blocked", "conflict_ids",
                           "manual_notes") if c in frame.columns]
    if columns:
        st.dataframe(frame[columns], hide_index=True, **_stretch(st.dataframe))


def _render_retrieval_comparison(st) -> None:
    frame, error = _read_csv(PROJECT_ROOT / "reports" / "compare_retrieval_results.csv")
    if frame is None:
        return
    _html(st, '<div class="dc-h">Comparaison BM25 / sémantique</div>')
    try:
        scored = frame[frame.get("scored", "") .str.casefold().isin(["true", "yes", "1", "oui"])] \
            if "scored" in frame else frame
        bm25 = scored["bm25_coverage"].astype(float).mean()
        semantic = scored["semantic_coverage"].astype(float).mean()
        winners = frame["winner"].value_counts().to_dict() if "winner" in frame else {}
        _html(st, _metrics_html([
            (f"{bm25:.0%}", "couverture moyenne BM25"),
            (f"{semantic:.0%}", "couverture moyenne sémantique"),
            (str(len(scored)), "questions notées"),
        ]))
        if winners:
            st.caption("Vainqueur par question : " + ", ".join(
                f"{key or '—'} : {value}" for key, value in winners.items()))
    except Exception:
        st.caption("Format inattendu : tableau brut affiché ci-dessous.")
    with st.expander("Tableau détaillé (reports/compare_retrieval_results.csv)"):
        st.dataframe(frame, hide_index=True, **_stretch(st.dataframe))


def _graph_scale() -> str:
    path = PROJECT_ROOT / "reports" / "graph_measurement_summary.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    nodes = re.search(r"\*\*Nodes:\*\*\s*(\d+)", text)
    edges = re.search(r"\*\*Directed edges:\*\*\s*(\d+)", text)
    if nodes and edges:
        return f" ({nodes.group(1)} nœuds, {edges.group(1)} arêtes)"
    return ""


def _render_limitations(st) -> None:
    _html(st, '<div class="dc-h">Limites connues</div>')
    _html(st, f"""
<ul class="dc-limits">
<li><b>Graphe partiel{_e(_graph_scale())}</b> : peu de relations d'interaction sont
modélisées. Une absence de relation dans le graphe ne prouve jamais l'absence de risque.</li>
<li><b>Pas de validation clinique</b> : les 14 désaccords de sources sont annotés avec l'aide
d'une IA et attendent la validation d'un pharmacien ; la qualification des relecteurs du
graphe n'est pas établie (docs/open_questions.md).</li>
<li><b>Garde-fou textuel strict</b> : la vérification est une comparaison de texte exact, pas
une implication sémantique ; des paraphrases correctes peuvent être bloquées.</li>
<li><b>Sources</b> : droits de réutilisation non établis pour ANPP, DailyMed et DzairPharma ;
une notice étrangère complète la source algérienne sans la remplacer.</li>
<li><b>Génération</b> : la réponse libre via LLM exige une clé Groq locale ; le cache de
réponses n'est pas une preuve d'appel fournisseur. Les modes sémantique et hybride exigent
l'index vectoriel local.</li>
</ul>
<p class="dc-help">Résumé issu de docs/open_questions.md, reports/final_summary.md et
reports/graph_measurement_summary.md.</p>
""")


def _render_evaluation(st) -> None:
    """Evaluation view: stored audit results, one-click 30-question run, limits."""
    import pandas as pd

    from src.normalize.units import norm_name
    from src.reconcile.curated_conflicts import find_conflicts_for_question

    questions_path = PROJECT_ROOT / "tests" / "test_questions.json"
    _html(st, '<div class="dc-h" style="margin-top:.2rem">Résultats d\'évaluation</div>')
    _html(st, '<p class="dc-help">Résultats déjà produits par le projet, puis relance '
              'reproductible du jeu de test. Les réponses peuvent venir du cache LLM ; '
              'le nombre d\'appels réels est visible dans la trace de chaque réponse.</p>')
    _render_new_questions_results(st)
    _render_retrieval_comparison(st)

    _html(st, '<div class="dc-h">Relancer le jeu de test</div>')
    if not questions_path.is_file():
        st.error(f"Jeu de test introuvable : {questions_path}")
        _render_limitations(st)
        return
    payload = json.loads(questions_path.read_text(encoding="utf-8"))
    questions = payload.get("questions", [])
    mode = st.selectbox(
        "Méthode de recherche pour l'évaluation",
        options=list(SEARCH_MODES),
        format_func=SEARCH_MODES.get,
        index=0,
        key="evaluation_search_mode",
    )
    if st.button(f"Lancer les {len(questions)} questions",
                 key="run_thirty_question_evaluation", **_stretch(st.button)):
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
                answer = pipeline.answer_question(question, mode=mode, trace=trace)
            except Exception as exc:  # keep the remaining questions running
                error = f"{type(exc).__name__}: {exc}"
            elapsed = time.perf_counter() - started
            expected_values = [str(v) for v in item.get("expected_values", []) if str(v).strip()]
            normalized_answer = norm_name(answer)
            missing = [v for v in expected_values if norm_name(v) not in normalized_answer]
            coverage = (1.0 if not expected_values
                        else 1.0 - (len(missing) / len(expected_values)))
            citation_report = trace.citation_report or {}
            conflict_ids = [str(c["conflict_id"]) for c in find_conflicts_for_question(question)]
            results.append({
                "id": item.get("id", ""),
                "category": item.get("category", ""),
                "question": question,
                "expected_behavior": item.get("expected_behavior", ""),
                "answer": answer,
                "answer_chars": len(answer),
                "elapsed_s": round(elapsed, 3),
                "expected_value_coverage": round(coverage, 3),
                "missing_expected_values": "; ".join(missing),
                "verified_citations": len(citation_report.get("verified", [])),
                "answer_blocked": bool(citation_report.get("answer_blocked", False)),
                "llm_error": str(trace.llm_error or ""),
                "run_error": error,
                "conflict_ids": ", ".join(conflict_ids),
            })
            progress.progress((index + 1) / max(1, len(questions)))
        status.caption("Évaluation terminée.")
        st.session_state["dawacheck_eval_results"] = results

    results = st.session_state.get("dawacheck_eval_results")
    if results:
        frame = pd.DataFrame(results)
        answered = int((frame["answer_chars"] > 0).sum())
        blocked = int(frame["answer_blocked"].sum())
        errors = int((frame["run_error"].str.len() > 0).sum())
        _html(st, _metrics_html([
            (f"{answered}/{len(frame)}", "réponses non vides"),
            (str(blocked), "bloquées par le contrôle des citations"),
            (str(errors), "erreurs d'exécution"),
            (f"{frame['expected_value_coverage'].mean():.0%}", "couverture moyenne des valeurs attendues"),
        ]))
        columns = ["id", "category", "question", "expected_value_coverage",
                   "missing_expected_values", "verified_citations", "answer_blocked",
                   "elapsed_s", "llm_error", "run_error", "conflict_ids"]
        st.dataframe(frame[columns], hide_index=True, **_stretch(st.dataframe))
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
            **_stretch(st.download_button),
        )
    _render_limitations(st)


# --------------------------------------------------------------------------
# Dose unit tool
# --------------------------------------------------------------------------
def _render_dose_tool(st) -> None:
    from src.tools.dose_checker import check_dose

    _html(st, '<div class="dc-h" style="margin-top:.2rem">Convertisseur d\'unités de dose</div>')
    _html(st, '<p class="dc-help">Convertit une masse entre mg, g, µg et mcg. Cet outil '
              'ne recommande aucune dose.</p>')
    dose_column, unit_column, action_column = st.columns([1, 1, 1])
    with dose_column:
        dose_value = st.number_input("Valeur", min_value=0.0, value=0.0,
                                     step=0.1, format="%.4f")
    with unit_column:
        dose_unit = st.selectbox("Unité", options=["mg", "g", "µg", "mcg"])
    with action_column:
        st.markdown("<div style='height: 1.8rem'></div>", unsafe_allow_html=True)
        submitted = st.button("Convertir en mg", **_stretch(st.button))
    if submitted:
        result = check_dose(dose_value, dose_unit)
        if result.status == "success":
            st.success(result.message)
        else:
            st.warning(result.message)
        with st.expander("Entrée et sortie de l'outil"):
            input_column, output_column = st.columns(2)
            with input_column:
                st.markdown("**Entrée**")
                st.caption(f"Valeur : {dose_value:g}")
                st.caption(f"Unité : {dose_unit}")
            with output_column:
                st.markdown("**Sortie**")
                st.caption("Outil : convertisseur d'unités de dose")
                st.caption(f"Statut : {result.status}")
                if result.normalized_value_mg is not None:
                    st.caption(f"Valeur en mg : {result.normalized_value_mg:g}")
                if result.status == "fallback":
                    st.caption(f"Repli : {result.message}")


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------
def _no_answer_yet(st) -> None:
    _html(st, '<div class="dc-card"><p class="dc-help" style="margin:0">Posez d\'abord '
              'une question dans l\'onglet « Question & réponse » : cette vue affichera '
              'ensuite le résultat correspondant.</p></div>')


def _render_question_tab(st) -> None:
    form_kind = st.radio(
        "Type de requête",
        options=["Question libre", "Interaction entre deux médicaments"],
        horizontal=True,
        label_visibility="collapsed",
    )

    if form_kind == "Question libre":
        with st.form("free_question_form"):
            question = st.text_area(
                "Votre question",
                key="question_text",
                placeholder="Ex. : Quelle est la forme et le dosage du méloxicam ?",
                height=100,
            )
            options_column, agent_column = st.columns([1, 1])
            with options_column:
                mode = st.selectbox(
                    "Méthode de recherche",
                    options=list(SEARCH_MODES),
                    format_func=SEARCH_MODES.get,
                    index=0,
                    key="question_search_mode",
                    help="Choisit comment les sources locales sont interrogées.",
                )
            with agent_column:
                st.markdown("<div style='height: 1.8rem'></div>", unsafe_allow_html=True)
                agent_mode = st.checkbox(
                    "Agent de recherche autonome (5 passages max.)",
                    value=False,
                    help=("Le modèle ne peut choisir que l'outil local search_documents. "
                          "La réponse passe par les mêmes contrôles de sources et de citations."),
                )
            submitted = st.form_submit_button("Rechercher dans les sources locales",
                                              **_stretch(st.form_submit_button))
        if submitted:
            if not question.strip():
                st.warning("Saisissez une question.")
            else:
                with st.spinner("Recherche et vérification en cours…"):
                    _render_answer(st, question, mode, agent_mode=agent_mode)
    else:
        with st.form("medicine_safety_lookup"):
            first_column, second_column = st.columns(2)
            with first_column:
                first_medicine = st.text_input("Premier médicament", placeholder="Ex. : ibuprofène")
            with second_column:
                second_medicine = st.text_input("Second médicament", placeholder="Ex. : spironolactone")
            interaction_mode = st.selectbox(
                "Méthode de recherche",
                options=list(SEARCH_MODES),
                format_func=SEARCH_MODES.get,
                index=0,
                key="interaction_search_mode",
                help="Choisit comment les sources locales sont interrogées.",
            )
            submitted = st.form_submit_button("Vérifier l'interaction documentée",
                                              **_stretch(st.form_submit_button))
        st.caption("Compare deux médicaments au graphe local et aux textes sources. "
                   "Aucune relation trouvée ne signifie pas « sans risque ».")
        if submitted:
            if not first_medicine.strip() or not second_medicine.strip():
                st.warning("Saisissez les deux noms de médicaments.")
            else:
                question = (f"Peut-on associer {first_medicine} et {second_medicine} ? "
                            "Quel est le niveau de l'interaction ?")
                with st.spinner("Recherche et vérification en cours…"):
                    _render_answer(st, question, interaction_mode)

    history = st.session_state.get("dawacheck_history", [])
    if len(history) > 1:
        with st.expander("Questions récentes"):
            for index, item in enumerate(history):
                st.button(item["question"], key=f"history_{index}",
                          on_click=lambda entry=item: st.session_state.update(last_qa=entry),
                          **_stretch(st.button))

    stored = st.session_state.get("last_qa")
    if stored:
        _html(st, f'<div class="dc-chips">{_chip("Méthode : " + SEARCH_MODES.get(stored.get("mode", "bm25"), "BM25"))}'
                  f'{_chip("Agent autonome" if stored.get("agent_mode") else "Recherche standard")}</div>')
        _display_answer(st, stored["question"], stored["answer"], stored["trace"])


def main() -> None:
    """Render the DawaCheck interface."""
    import streamlit as st

    st.set_page_config(page_title="DawaCheck", page_icon="💊", layout="wide")
    dark = st.session_state.get("dark_mode", False)
    header_column, toggle_column = st.columns([14, 1], vertical_alignment="center")
    with header_column:
        _html(st, """
<div class="dc-top"><div class="dc-brand"><div class="dc-logo" aria-hidden="true"><div class="dc-capsule"></div></div>
<div><p class="dc-title">DawaCheck</p>
<p class="dc-sub">Réponses sourcées sur les médicaments : chaque information renvoie au passage exact.</p></div></div>
<span class="dc-badge-local">Local-first · recherche documentaire</span></div>
""")
    with toggle_column:
        st.button(
            "",
            icon=":material/light_mode:" if dark else ":material/dark_mode:",
            help="Passer en mode clair" if dark else "Passer en mode sombre",
            key="theme_button",
            on_click=lambda: st.session_state.update(dark_mode=not dark),
        )
    _apply_styles(st, dark)
    _html(st, f'<div class="dc-disclaimer"><b>Périmètre :</b> {_e(DISCLAIMER)}</div>')

    tab_qa, tab_trace, tab_compare, tab_eval, tab_dose = st.tabs([
        "Question & réponse",
        "Trace du raisonnement",
        "Comparaison avec le modèle seul",
        "Résultats d'évaluation",
        "Convertisseur de dose",
    ])
    with tab_qa:
        _render_question_tab(st)
    # Read AFTER the question tab ran, so a fresh answer is visible everywhere.
    stored = st.session_state.get("last_qa")
    with tab_trace:
        if stored:
            _render_trace(st, stored["question"], stored["answer"], stored["trace"])
        else:
            _no_answer_yet(st)
    with tab_compare:
        if stored:
            _render_model_alone_comparison(st, stored["question"], stored["answer"], stored["trace"])
        else:
            _no_answer_yet(st)
    with tab_eval:
        _render_evaluation(st)
    with tab_dose:
        _render_dose_tool(st)



if __name__ == "__main__":
    main()
