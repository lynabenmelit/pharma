# DawaCheck

DawaCheck is a local-first medicine-information assistant. It builds a
searchable corpus from pharmaceutical documents, cleans and annotates the
corpus, and retrieves relevant passages with BM25, semantic similarity, or a
hybrid ranker. For medicine safety questions, it also applies sourced
knowledge-graph rules; Groq generates evidence-grounded answers from the
retrieved passages and structured graph findings.

The project is intended for document retrieval, experimentation, and
evaluation. It is **not** a diagnostic tool and must not replace a doctor,
pharmacist, official product information, or emergency services.

## What the project does

The complete workflow is:

1. Collect trusted PDFs, HTML files, text files, and optional Excel data.
2. Record source URLs, dates, local paths, hashes, language, and authority in
   `data/provenance.csv`.
3. Extract supported source files into plain text.
4. Clean text and reject empty, corrupt, or duplicate documents.
5. Normalize medicine names, doses, forms, and ATC identifiers.
6. Split cleaned documents into bounded overlapping chunks.
7. Retrieve relevant chunks with BM25, semantic similarity, or hybrid search.
8. For interaction and contraindication questions, resolve medicine names and
   check the local graph without generalizing product-specific evidence.
9. Refuse configured out-of-scope and personal-treatment requests before
   retrieval or model generation.
10. Send selected local passages and applicable graph evidence to Groq.
11. Display the answer with citations and official source URLs.
12. Evaluate retrieval, citations, answer facts, and refusal behavior against
    fixed test cases.

Standard search retrieves passages from the user's question before answer
generation. The free-text search interface also offers an optional autonomous
agent mode, which is off by default. When enabled, Groq first proposes a JSON
call to the single allowlisted `search_documents` tool. The application
validates the tool name and query, searches only the local corpus, and returns
at most five passages; it does not execute arbitrary model-generated code or
other tools. The answer then uses the same evidence and citation checks as
standard search. When a query names a medicine found in corpus metadata, the
agent search prefers passages whose medicine metadata matches that query.
Recognized English/French leaflet and side-effect terms are expanded across
both languages before local retrieval. Agent mode makes an additional model
request for planning.

Recognized personal medication-selection requests are refused before
retrieval, in either mode. The refusal is:

>Je ne peux pas vous recommander un médicament : cela relève d'un avis médical personnalisé. Je vous conseille de consulter un médecin ou un pharmacien.

The model is not the primary search index and does not receive the expected
evaluation answers.

Model-generated answers must use source wording verbatim, with a matching
citation. The pipeline checks claims against retrieved source text (and the
corresponding local text file when available), adds citations only for exact
source matches, and blocks unsupported claims. This is a conservative
exact-text check, not a general semantic-entailment system; paraphrases may be
blocked and cited passages should still be reviewed.

When a question names a medicine found in corpus metadata, retrieval excludes
candidate passages for other medicines. For indications questions, the app
expands the matching source to section 4.1 before sending context to Groq. If
the generated answer fails exact claim verification or omits entries from that
section, the app falls back to the full section with its original wording and
citations.

For a question about a named product's adverse effects, when its ANPP leaflet
is retrieved, the app extracts the product's section 4.8 locally instead of
asking the model to summarize the table. The output omits PDF table headings,
frequency definitions, and page-break noise; it groups wrapped lines when
possible and cites each retained source entry. Frequencies are not inferred
when the extracted table does not clearly associate them with individual
effects. The source remains an extracted document, so its formatting and
table associations should be checked against the official leaflet.

Questions about dosage forms, labeled posology, contraindications, and adverse
effects use verified local source sections directly when available. Verified
interaction graph findings are also returned without an LLM request. If Groq is
rate-limited, the app reports the provider error and tries a citation-checked
local excerpt fallback instead of crashing.
For explicitly named multi-ingredient products, form/dosage retrieval also
checks matching cleaned sources in `data/clean_docs.csv` when they are missing
from the chunk index; it does not infer strengths absent from those sources.

The medicine-question and interaction forms each let the user select BM25,
semantic, or hybrid retrieval. If a generated answer is blocked by the exact
source-wording check, the pipeline may return up to four relevant sentences
verbatim from already-retrieved local sources; each sentence still passes the
same citation verification. The execution trace displays selected source
documents, graph findings, citation outcome, configured Groq model, and
per-request or cache usage when available.

For interaction questions, retrieval expands the query with interaction terms
and keeps retrieved ANSM thesaurus passages ahead of medicine-specific
documents. Semantic mode also includes BM25 candidates for interaction
queries and for named medicines missing from its vector results. This improves
access to local evidence without adding unverified interaction edges to the
knowledge graph.

## Repository layout

```text
pharma/
├── README.md
├── requirements.txt
├── config.py
├── .env                         # local secrets; ignored by Git
├── app/
│   └── app.py                  # Streamlit user interface
├── cache/
│   └── llm_cache.json          # cached model responses
├── data/
│   ├── raw/                    # original source files; never edited
│   │   ├── anpp/
│   │   ├── ansm/
│   │   ├── base-donnees_publique.medicaments/
│   │   ├── dailyMed/
│   │   ├── dzairPharma/
│   │   └── nomenclature/
│   ├── text/                   # extracted text, mirroring data/raw/
│   ├── text_clean/             # cleaned text used for chunking
│   ├── processed/              # space for processed source artifacts
│   ├── vector_db/              # locally built semantic index (gitignored; rebuild, see below)
│   ├── provenance.csv          # source registry and provenance metadata
│   ├── clean_docs.csv          # accepted-document quality metadata
│   ├── rejected.csv            # rejected documents and reasons
│   ├── medicaments_40.xlsx     # input nomenclature workbook
│   ├── medicaments_clean.csv   # normalized nomenclature output
│   ├── graph/
│   │   ├── vocab.csv            # graph entity and relation vocabulary
│   │   ├── triples_template.csv # working triples for the graph
│   │   ├── triples_sample.csv   # 10 sample triples from the nomenclature
│   │   ├── triples_p2.csv       # medicine identity and nomenclature slice
│   │   ├── triples_p3.csv       # ANSM interactions with explicit levels
│   │   ├── triples_p4.csv       # ANPP contraindications: RCP product to condition
│   │   ├── triples_p4_rejected.csv # P4 model outputs rejected by source checks
│   │   ├── vocab_p4_additions.csv # entities proposed by P4 extraction
│   │   ├── vocab_p4_merged.csv  # base vocabulary plus P4 entities
│   │   ├── triples_merged.csv   # merged P2-P4 triples
│   │   ├── vocab_merged.csv     # base vocabulary plus P4 entities
│   │   ├── pharma_knowledge_graph.graphml # loaded P2-P4 graph
│   │   ├── evidence_candidates.csv # source excerpts awaiting review
│   │   ├── triples_step3.csv    # extracted indications, effects, and contraindications
│   │   ├── triples_step3_rejected.csv # candidates rejected during source checks
│   │   ├── vocab_step3_additions.csv # entities proposed by Step 3 extraction
│   │   └── vocab_step3_merged.csv # base vocabulary plus proposed entities
│   ├── chunks.jsonl            # retrieval corpus: one JSON object per line
│   └── chunks_report.json      # chunking statistics
├── src/
│   ├── graph/
│   │   ├── extract_evidence_candidates.py # extract source excerpts for review
│   │   ├── extract_contraindications.py # P4 RCP product-to-condition extraction
│   │   ├── assemble_week3_graph.py # P5 merge, validate, load, and draw
│   │   ├── extract_relations.py # LLM-assisted Step 3 relation extraction
│   │   ├── verify_triples.py   # review extracted Step 3 triples
│   │   └── check_triples.py    # validate triples against the vocabulary
│   ├── reasoning/
│   │   └── medicine_rules.py   # brand resolution and graph rule implementations
│   ├── llm.py                  # Groq API call, retries, and response cache
│   ├── agent.py                # allowlisted autonomous search planning
│   ├── collect/
│   │   ├── scraper.py          # download helper with no import side effects
│   │   └── add_hashes.py       # add SHA-256 hashes to provenance.csv
│   ├── extract/
│   │   ├── extractor.py        # PDF, HTML, and text extraction
│   │   ├── extract_text.py     # text-cleaning helper
│   │   ├── prepare.py          # cleaning, filtering, metadata, quality flags
│   │   └── xlsx_to_text.py     # optional workbook-to-text conversion
│   ├── normalize/
│   │   ├── units.py            # names and dose parsing
│   │   ├── nomenclature.py     # workbook normalization
│   │   └── normalizer.py       # exact and fuzzy medicine resolution
│   ├── search/
│   │   ├── chunk_documents.py  # chunk generation and metadata
│   │   ├── bm25.py             # tokenization and BM25 retrieval
│   │   ├── embedder.py         # shared embedding model helpers
│   │   ├── semantic.py         # FAISS/cosine-similarity retrieval
│   │   ├── vector_store.py     # vector index persistence
│   │   └── rag_pipeline.py     # retrieval, fusion, context, and answers
│   ├── reconcile/              # provenance and accepted-document reconciliation
│   └── verify/                  # answer citation verification
├── tests/
│   ├── test_questions.json     # 30-question evaluation set
│   ├── test_bm25.py
│   ├── test_build_faiss_index.py
│   ├── test_chunk_documents.py
│   ├── test_normalizer.py
│   ├── test_rag_pipeline.py
│   ├── test_agent.py           # allowlisted search planning and refusal checks
│   ├── test_app_startup.py     # imports when launched from the app directory
│   ├── test_rules_week4.py     # graph reasoning and multi-hop interactions
│   ├── test_rules_real_graph.py # rules checked against the merged graph
│   ├── run_eval.py             # model evaluation script
│   ├── run_retrieval_eval.py   # source-hit evaluation (no LLM calls)
│   ├── test_graph_candidate_extraction.py # graph evidence extraction checks
│   ├── test_graph_validator.py # graph vocabulary and triple checks
│   ├── results_rerun_30.csv    # resumable 30-question evaluation results
│   └── results_refusal_regression_20261201.csv # refusal regression results
├── reports/
│   ├── rerun_30_comparison.xlsx # evaluation summary and citation audit
│   ├── refusal_regression_20261201.xlsx # refusal regression report
│   └── retrieval_only_30.csv   # retrieval-only source-hit results
└── notebooks/                  # exploratory notebook workspace
```

## Knowledge graph ontology

The knowledge graph is defined by `data/graph/vocab.csv`, which specifies
allowed entity types, relations, and controlled entity identifiers. Identifiers
use lowercase, unaccented ASCII words separated by underscores; readable text
values, such as strengths or dosage forms, remain literal values.

Graph triples use the following nine-column contract:

```text
subject, subject_type, relation, object, object_type, source_file,
authority_level, collected_on, passage
```

`source_file` is repository-relative, and every `passage` must appear in the
referenced source. `authority_level` ranges from 1 to 4. `collected_on` may be
left blank when the collection date is unknown.

Interaction severity is represented in the relation name, so the nine-column
contract does not need an extra level field:

| Relation suffix | ANSM level |
|---|---|
| `:CI` | Contre-indication |
| `:AD` | Association déconseillée |
| `:PE` | Précaution d'emploi |
| `:APEC` | À prendre en compte |

Interaction endpoints may be active ingredients or therapeutic classes. The
vocabulary declares the allowed endpoint-type combinations for each
level-specific relation. Keep the ANSM subject and object as single canonical
IDs (lowercase, unaccented, underscore-separated); do not create a new entity
for spelling, accent, or brand variants. Where ANSM explicitly describes a
class-level interaction, record the class-level edge and retain its exact
qualifier or dose condition in the cited passage. Assign a level only when the
source explicitly supports it; a risk description by itself is not enough to
infer CI, AD, PE, or APEC.

The Week 3 P3 interaction slice is `data/graph/triples_p3.csv`. It uses the
September 2023 ANSM interaction thesaurus, authority level `3`, and the
collection date recorded for that source. The rows preserve the ANSM
class-level statements rather than expanding them into unsupported drug-level
claims. Validate the slice before merging it:

```powershell
python -m src.graph.check_triples data/graph/triples_p3.csv
```

The thesaurus itself notes that a missing interaction entry does not establish
safety and that the product-specific RCP should also be consulted. Accordingly,
the graph must report a missing path as “not found in our sources,” never as
“safe.”

The broad working nomenclature file, `data/graph/triples_template.csv`,
contains 318 triples covering 40 medicine records. It includes
brand-to-active-ingredient mappings, ATC codes, therapeutic classes, strengths,
and dosage forms. Strength and form attributes are associated with active
ingredients rather than individual brands because the nomenclature records
them at ingredient level.

The Week 3 P5 graph does not merge all 318 template triples. Verified row
counts in this checkout (2026-12-14 audit): `triples_p2.csv` has 90 rows,
`triples_p3.csv` has 8 rows, `triples_p4.csv` has 49 rows, and the merged
`triples_merged.csv` has 148 rows. Earlier text stating 89 P2 rows and a
143-row merged graph was stale; see `docs/audit.md`. The 318-row template
and the focused slices describe different scopes, not missing rows.
The 30-triple review CSV records 30 `yes` quote-support judgments and 29 `yes`,
one `unclear` clinical-correctness judgment. Qualified reviewer credentials
are not established by that CSV, so qualified clinical validation remains
unverified; see
`reports/graph_triples_manual_review.md`.

`data/graph/triples_sample.csv` demonstrates the CSV contract with 10 sample
triples. `data/graph/evidence_candidates.csv` contains automatically extracted
review excerpts for indications, adverse effects, contraindications, and
interactions. Candidate excerpts are not validated triples and must be reviewed
before inclusion in the working graph.

### Ontology summary

Examples below illustrate the entity types only; the clinical examples do not
assert that a particular medicine has that indication, adverse effect, or
contraindication. Interactions are graph edges, not separate entity nodes;
their endpoints can be active ingredients or therapeutic classes.

| Type | Definition | Example | Possible relations |
|---|---|---|---|
| `medicament` | A commercial medicine or brand name found in a source. | DOLI-BIEN | Subject of `brand_of`, `indicated_for`, `may_cause`, `contraindicated_in`. |
| `active_ingredient` | A medicine's active substance, usually identified by its DCI. | paracetamol | Object of `brand_of`; subject of `has_atc`, `belongs_to`, `has_form`, `has_strength`, and interaction relations. |
| `therapeutic_class` | A therapeutic class recorded in the nomenclature or ANSM thesaurus. | Anti-inflammatoires non stéroïdiens (AINS) | Object of `belongs_to` and endpoint of interaction relations. |
| `indication` | A condition or symptom a source says a medicine is used for. | Pain (illustrative) | Object of `indicated_for`. |
| `adverse_effect` | An unwanted effect reported by a source. | Nausea (illustrative) | Object of `may_cause`. |
| `contraindication` | A condition or situation in which a source says a medicine must not be used. | Hypersensitivity (illustrative) | Object of `contraindicated_in`. |
| `atc_code` | An ATC classification code. | N02BE01 | Object of `has_atc`. |
| `literal` | A text value such as a strength or dosage form. | 500 mg (illustrative) | Object of `has_strength` or `has_form`. |

| Relation | Subject type | Object type | Meaning |
|---|---|---|---|
| `brand_of` | `medicament` | `active_ingredient` | The commercial name is associated with the active ingredient. |
| `has_atc` | `active_ingredient` | `atc_code` | The ATC code is listed for the active ingredient. |
| `belongs_to` | `active_ingredient` | `therapeutic_class` | The active ingredient is listed in the therapeutic class. |
| `has_strength` | `active_ingredient` | `literal` | The listed strength belongs to the active ingredient. |
| `has_form` | `active_ingredient` | `literal` | The listed dosage form belongs to the active ingredient. |
| `indicated_for` | `medicament` | `indication` | A source states that the medicine is used for the indication. |
| `may_cause` | `medicament` | `adverse_effect` | A source reports the adverse effect for the medicine. |
| `contraindicated_in` | `medicament` | `contraindication` | A source says not to use the medicine in the situation. |
| `interacts_with` | `active_ingredient` | `active_ingredient` | An interaction without an encoded level; use a level-specific predicate when the source provides one. |
| `interacts_with:CI` | `active_ingredient` or `therapeutic_class` | `active_ingredient` or `therapeutic_class` | Contra-indication-level interaction. |
| `interacts_with:AD` | `active_ingredient` or `therapeutic_class` | `active_ingredient` or `therapeutic_class` | Discouraged-association-level interaction. |
| `interacts_with:PE` | `active_ingredient` or `therapeutic_class` | `active_ingredient` or `therapeutic_class` | Precaution-level interaction. |
| `interacts_with:APEC` | `active_ingredient` or `therapeutic_class` | `active_ingredient` or `therapeutic_class` | Interaction to be taken into account. |

Validate a triples CSV from the repository root with:

```powershell
python -m src.graph.check_triples
python -m src.graph.check_triples data/graph/triples_sample.csv
```

The default command checks the working file. Pass a different
triples CSV or vocabulary with `python -m src.graph.check_triples path\to\triples.csv`
and `--vocabulary path\to\vocab.csv`.

Generate a review file of source excerpts with:

```powershell
python -m src.graph.extract_evidence_candidates
```

`data/graph/evidence_candidates.csv` contains unverified excerpts about
indications, contraindications, adverse effects, interactions, forms, and
strengths. `source_check=quote_found` means the excerpt appears in the named
source; it does not confirm the medical claim. Review and normalize candidates
before adding them to the working triples file. The extractor does not decide
whether a medical claim is correct.

### Graph extraction workflows

The graph folder contains separate deliverables; do not treat them as one
interchangeable triples file:

- `triples_p2.csv` records medicine names, active ingredients, classes, ATC
  codes, strengths, and forms from the nomenclature.
- `triples_p3.csv` records the sourced ANSM interaction levels described
  above. Its endpoints use the vocabulary's canonical ingredient or class IDs.
- `triples_p4.csv` is the focused Week 3 P4 extraction: `contraindicated_in`
  edges from the commercial product and form named in an ANPP RCP to a
  condition. This is not a drug-drug interaction dataset.
- `triples_step3.csv` is the earlier LLM-assisted extraction of
  medicine-to-indication, medicine-to-adverse-effect, and
  medicine-to-contraindication relations from the chunk corpus. The extractor
  also writes rejected candidates and vocabulary additions; rejection reasons
  and exact-source passage checks must be reviewed before merging those rows.

To regenerate Step 3 candidates for review:

```powershell
python -m src.graph.extract_relations --limit 20
python -m src.graph.verify_triples
```

The extraction command writes `triples_step3.csv`,
`triples_step3_rejected.csv`, `vocab_step3_additions.csv`, and
`vocab_step3_merged.csv`. The verification command writes
`triples_step3_verified.csv` and `triples_step3_flagged.csv`; these two files
are generated outputs and may not exist until verification is run.

Both scripts call the configured Groq model and can update
`cache/llm_cache.json`; neither is required to validate or use the P3
interaction CSV. Check with the cache owner before running or committing cache
changes. A successful passage check establishes that a quote exists in the
source, not that the extracted clinical relation is correct.

### P4: RCP contraindications

Run the dedicated P4 extractor from the repository root:

```powershell
python -m src.graph.extract_contraindications
python -m src.graph.check_triples data/graph/triples_p4.csv --vocabulary data/graph/vocab_p4_merged.csv
```

The extractor reads contraindication sections from eligible ANPP product
information registered in `data/provenance.csv`. Each subject is the commercial
product and form named in that RCP, not a generic active ingredient, so
product-specific contraindications are not applied to other formulations.
Known combination products remain excluded. Its JSON prompt asks Groq for
explicit product-to-condition contraindications only; medicine interactions,
warnings, and precautions are excluded. It verifies each returned passage
against both the candidate excerpt and its source file.

Outputs are `triples_p4.csv`, `triples_p4_rejected.csv`,
`vocab_p4_additions.csv`, and `vocab_p4_merged.csv`. Responses use the shared
`cache/llm_cache.json`. The run summary reports Groq request attempts
(including retries), cache hits, and successful responses separately; this
distinguishes actual API usage from excerpts processed. Use `--drug NAME` to
filter by the medicine name in provenance or `--limit N` to cap the excerpts.
These options regenerate the P4 output files with only the selected subset;
they do not append to an existing full extraction. The source check verifies
quote presence, not the clinical correctness of an LLM-extracted relation;
review triples before relying on them. These steps document and validate the
P4 graph only; they do not describe an application-level safety lookup.

### P5: Merge, load, and visualize the graph

Run the Week 3 graph assembly from the repository root:

```powershell
python -m src.graph.assemble_week3_graph
```

The script merges P2 nomenclature, P3 ANSM interactions, and P4 ANPP
contraindications into `data/graph/triples_merged.csv`. It builds a fresh
`vocab_merged.csv` from the current `vocab.csv` and P4 vocabulary additions,
validates every merged triple and source passage, and loads the result as a
directed multigraph in GraphML format. The focused PNG draws the ten requested
active ingredients and their directly connected records. P4's
product-and-form-specific nodes are preserved in the full graph and are not
incorrectly linked to generic ingredients. The older `triples_step3.csv`
dataset is excluded because it is a separate, unverified extraction.

Outputs include `data/graph/pharma_knowledge_graph.graphml`,
`reports/week3_ten_medicines_graph.png`, and
`reports/week3_graph_report.md`. The report summarizes merge counts,
validation, and graph-coverage limitations.

### Multi-hop interaction traversal

The reasoning layer preserves the route used to match an interaction. For a
brand query, the route can be `medicament -> active_ingredient ->
therapeutic_class -> interacts_with:<level> -> active_ingredient` (or a
class-level endpoint). The returned finding includes this path and its source
passage, so class-level ANSM statements are not presented as unsupported
product-level claims. Product contraindications remain separate and are only
looked up for the named product/form; they are never generalized through the
active-ingredient or therapeutic-class links.

When multiple supported interaction paths are found, the highest documented
severity is reported first (`CI`, `AD`, `PE`, then `APEC`). A missing path is
reported as “not found in our sources,” never as “safe.” Unknown or ambiguous
medicine names and interaction questions that do not identify exactly two
medicines stop for clarification rather than producing a graph-based
conclusion.

## Requirements

- Python 3.10 or newer is recommended.
- A Groq API key is required only when an uncached answer must be generated.
- The project uses local files for extraction, cleaning, chunking, and BM25
  retrieval.

Install the dependencies listed in `requirements.txt`:

| Package | Purpose |
|---|---|
| `requests` | HTTP requests to the Groq API |
| `python-dotenv` | Loading `.env` variables |
| `pandas` | Tabular data processing |
| `openpyxl` | Excel input and evaluation output |
| `beautifulsoup4` | HTML parsing support |
| `pymupdf` | PDF text extraction |
| `rank_bm25` | BM25 keyword retrieval |
| `rapidfuzz` | Typo-tolerant medicine matching |
| `streamlit` | Web application |
| `sentence-transformers` | Multilingual text embeddings |
| `faiss-cpu` | Vector similarity search |

## Installation

From the repository root in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If PowerShell execution policy prevents activation, use the virtual
environment interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Create a `.env` file in the repository root:

```text
GROQ_API_KEY=your_groq_api_key
```

`.env`, virtual environments, Python caches, and `.pyc` files are ignored by
Git. Never commit an API key.

## Configuration

There are two configuration modules:

- `config.py` contains the model name and basic top-level paths.
- `src/prep_config.py` contains data-preparation paths and quality thresholds.

Current model and API behavior:

- API endpoint: Groq OpenAI-compatible chat-completions endpoint.
- Model: `openai/gpt-oss-120b`.
- Temperature used by the app: `0.3`.
- Request timeout: 60 seconds.
- Network errors and server errors are retried up to five attempts, subject to
  a 60-second cumulative wait budget. HTTP 429 returns immediately and places
  the provider in a `Retry-After` cooldown; local evidence fallbacks remain
  available during that cooldown.
- Successful responses are cached in `cache/llm_cache.json`.
- Cache keys include the model, system prompt, user prompt (including
  structured graph evidence), run number, and temperature.

The data-preparation defaults are:

- minimum accepted text length: 300 characters;
- maximum garbage-character ratio: 0.25;
- dose outlier absolute cap: 10,000 mg;
- authority level: ANPP `1`, nomenclature `2`, DailyMed/ANSM/EMA `3`, and
  unknown sources `5` (lower is more authoritative).

## Preparing the corpus

Run commands from the repository root. The normal pipeline is:

```powershell
.\.venv\Scripts\python.exe src\extract\extractor.py
.\.venv\Scripts\python.exe src\extract\prepare.py
.\.venv\Scripts\python.exe src\normalize\nomenclature.py
.\.venv\Scripts\python.exe src\search\chunk_documents.py
```

### 1. Add source files

Place source files below the appropriate folder in `data/raw/`. The extractor
supports:

- `.pdf` through PyMuPDF;
- `.txt`;
- `.html` and `.htm`.

The directory layout below `data/raw/` is reproduced below `data/text/`.
Unsupported files are skipped by the extractor. Raw files are never modified.

For each source, add or update a row in `data/provenance.csv`. Record
`published_on` as the verified publication/update date and `source_version` as
the source's visible version label when available. Leave either field blank
when it cannot be verified; `collected_on` is never a substitute. The registry
also records a SHA-256 hash of the extracted local text snapshot. This hash is
verified against the current text file and identifies local content, but it
does not establish the source's official publication date or version. The
registry contains fields such as:

```text
doc_id, drug, source, url, collected_on, raw_path, text_path, sha256,
terms_checked, remarks, published_on, source_version
```

The URL is later used to display the official source link in the app.

The optional downloader can be used from Python:

```python
from pathlib import Path
from src.collect.scraper import download_document

download_document(
    "https://example.org/document.pdf",
    Path("data/raw/example/document.pdf"),
)
```

The downloader uses a `DawaCheck/0.1` user agent, a 30-second timeout, and has
no network side effect when the module is imported. Check each site's terms,
robots policy, and redistribution rules before collecting documents.

### 2. Extract text

```powershell
.\.venv\Scripts\python.exe src\extract\extractor.py
```

Optional source and destination directories are supported:

```powershell
.\.venv\Scripts\python.exe src\extract\extractor.py `
  --source data\raw `
  --destination data\text
```

For Excel workbooks that should also become searchable text:

```powershell
.\.venv\Scripts\python.exe src\extract\xlsx_to_text.py
```

The workbook converter preserves sheet names and writes tab-separated rows
under the same relative folder structure in `data/text/`.

### 3. Clean and quality-check text

```powershell
.\.venv\Scripts\python.exe src\extract\prepare.py
```

The preparation step:

- normalizes Unicode and common ligatures;
- removes control characters, URLs, repeated short headers, and footers;
- rejoins words split across line endings;
- detects French, English, and Arabic text heuristically;
- fills missing metadata from `provenance.csv` or the file itself;
- normalizes medicine names without accents;
- extracts detected doses and converts comparable doses to mg;
- rejects text shorter than 300 characters;
- rejects text whose garbage-character ratio exceeds 0.25;
- rejects normalized duplicates;
- flags dose and document-length outliers without deleting them.

Outputs:

| File | Description |
|---|---|
| `data/text_clean/` | Accepted cleaned text, preserving source folders |
| `data/clean_docs.csv` | Accepted documents, metadata, dose data, and flags |
| `data/rejected.csv` | Rejected files and `too_short`, `ocr_garbage`, or duplicate reasons |
| `reports/week1_prep_report.json` | Counts by source and rejection/quality summary |

Quality flags are for review. A large dose can be legitimate when a notice
contains multiple strengths or concentration units.

## Corpus and evaluation counts

| Measure | Count | Meaning |
|---|---:|---|
| Collected/provenance entries | 132 rows | Entries recorded in `data/provenance.csv`; not a count of accepted cleaned files |
| Accepted after cleaning | 127 rows | Entries in `data/clean_docs.csv` |
| Rejected during cleaning | 2 rows | Entries and reasons in `data/rejected.csv` |
| Retrieval passages | 3,643 | Non-empty records in `data/chunks.jsonl` (verified 2026-12-14; earlier 3,982 figure was stale) |
| Evaluation questions | 30 | Questions in `tests/test_questions.json` |
| Historical comparison subset | 10 | 6 answer questions + 4 refusal/out-of-scope questions, 3 runs each |
| Historical answer runs per mode | 18 | 6 answer questions × 3 runs; refusal runs are additional |
| Full rerun | 270 | 30 questions × 3 retrieval modes × 3 runs |

These are row counts, not a one-to-one accounting equation. The current
reconciliation finds 0 accepted documents without provenance and 4 provenance
entries without an accepted clean-document row: three source files are missing
(`biprotens`, `ariclare`, `claridar`), and the ceftriaxone text is not in the
accepted clean-document set. Two clean-text files also lack accepted rows;
the ANPP diclofenac text is a duplicate alias of the canonical Biofenac
snapshot, not a separate provenance entry.
One DailyMed text path is duplicated: both records point to the same raw file
and hash but have different recorded collection dates, so the conflict needs
original evidence. Run
`.\.venv\Scripts\python.exe -m src.reconcile.provenance` to regenerate the
details in `reports/provenance_reconciliation.json`.

### Version and conflict management

- Resolution precedence is implemented by `src/reconcile/conflicts.py`: the
  national nomenclature is preferred for names, ATC codes, forms and strengths;
  ANPP RCP documents are preferred for product-specific contraindications;
  ANSM/BDPM regulatory sources follow, then DailyMed and DzairPharma.
- The same priority order is applied to source context sent to the answer LLM.
  Its prompt also directs it to use the source most authoritative for the claim,
  disclose unresolved disagreements with citations, and distinguish collection
  dates from source publication/update dates. It must not use outside knowledge;
  when no local source supports an answer, it returns an explicit not-found
  response.
- When authority is equal, prefer the latest verified `published_on` date.
  `source_version` is retained as an auditable label; `collected_on` is only
  the collection date, not a version date. Conflicting values are not silently
  overwritten, and missing/ambiguous official version metadata requires dated
  manual review. The report separately counts verified local snapshot hashes,
  which are never substituted for official version labels. Run
  `.\.venv\Scripts\python.exe -m src.reconcile.conflicts` to write
  `reports/source_conflict_resolution.json`.
- To record manual decisions, run
  `.\.venv\Scripts\python.exe -m src.reconcile.conflicts --init-reviews`.
  Complete `reports/source_conflict_reviews.csv` with a reviewer, `YYYY-MM-DD`
  date, decision, selected evidence, and rationale. Rerun the conflict report;
  only complete dated reviews count as resolved.
- Raw files under `data/raw/` and collected text under `data/text/` are
  immutable inputs. Cleaned outputs and graph CSV files must be regenerated
  through reviewed scripts and committed without force-pushing or rewriting
  shared history.
- Real semantic disagreements (dose ceilings, ATC codes, indication scope)
  are annotated in `data/conflicts_curated.csv` (14 conflicts, every quoted
  passage verified verbatim against the local snapshot by
  `src/reconcile/curated_conflicts.py`). The intended source is shown as
  retained and the divergent source is flagged — never silently dropped —
  both in the UI (`app/app.py`) and appended to pipeline answers. All 14 are
  AI-annotated and still `pending_pharmacist_review`; see
  `reports/source_conflicts_curated.json` and `docs/open_questions.md`.

### Source collection and terms

- The source-by-source evidence gaps are tracked in [`docs/sources.md`](docs/sources.md).
  Dated crawler snapshots and response evidence are under
  [`docs/sources_snapshots/2026-12-10/`](docs/sources_snapshots/2026-12-10/);
  the current review is in
  [`reports/source_policy_audit_2026-12-10.md`](reports/source_policy_audit_2026-12-10.md).
  Full terms pages are not copied into the repository; the report records
  URLs, retrieval results, hashes where available, and concise findings.
  Neither the snapshots nor the report establish per-document authorization
  or legal compliance.
  The dataset owner reported that collection was manual across the source
  set, but the method is not recorded per document and does not resolve the
  missing provenance rows.
- The BDPM download page provides an explicit open-license reuse framework
  for its downloadable data, conditioned on source and update-date
  attribution, no alteration/misrepresentation, and no implied official
  endorsement. Verify the actual data-version date in any reused output.
- The ANSM legal notice describes prior written authorization for use outside
  personal, educational, or non-commercial purposes. Confirm the scope of this
  project and any redistribution before claiming permission.
- For ANPP, DzairPharma, DailyMed, and MIPH, the online check did not establish
  content-reuse permission. `robots.txt` and privacy notices are not reuse
  licenses; public accessibility alone is not permission.
- Do not externally redistribute source material based only on `terms_checked`.
  The BDPM license applies only to covered downloadable data and its stated
  conditions; ANSM use is scope-limited; rights for the other 127 provenance
  rows remain unverified. Obtain written authorization or authoritative terms
  before release.
- `terms_checked` now records the 2026-12-10 source-level case on all 132
  provenance rows. These labels are not per-document terms reviews or legal
  conclusions.

The reconciliation also shows differing source labels between the provenance
and cleaning files (including `MIPH` and `nomenclature`); see the JSON report
before attributing every cleaned document to a provenance source.
When source metadata has no collection date, `data/clean_docs.csv` may use the
input file's modification time; do not treat that fallback as a verified
collection date.

### 4. Normalize nomenclature

```powershell
.\.venv\Scripts\python.exe src\normalize\nomenclature.py
```

The workbook cleaner:

- accepts slightly different column headings by matching keywords;
- removes empty rows and trims text cells;
- removes rows with neither a brand nor a DCI;
- creates accent-free normalized name columns;
- converts doses to mg when possible;
- marks dose outliers and unparsed doses;
- normalizes pharmaceutical forms and ATC codes;
- creates a canonical key in the form `dci|dose_mg|form`;
- removes duplicate rows.

The output is `data/medicaments_clean.csv`.

`MedicineResolver` can then resolve a query by exact DCI, brand, or ATC code,
and falls back to RapidFuzz matching. It returns an explicit `matched`,
`ambiguous`, or `unknown` result rather than silently selecting a medicine.

### 5. Build retrieval chunks

```powershell
.\.venv\Scripts\python.exe src\search\chunk_documents.py
```

Chunking reads `data/text_clean/` and writes:

- `data/chunks.jsonl`: one JSON object per chunk;
- `data/chunks_report.json`: document count, chunk count, and size statistics.

Chunks are paragraph-aware, no larger than 1,500 characters, and use up to
200 characters of word-boundary overlap. Each chunk includes:

```text
chunk_id, document, document_path, source, drug, drug_norm,
url, language, authority, chunk_index, n_chunks, n_chars, text
```

`data/chunks_report.json` records chunk-size statistics. Regenerate it after
changing the corpus; the row counts above are refreshed independently from
their CSV/JSONL sources.

## Running the application

From the repository root, start the Streamlit interface:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app\app.py
```

Open the local URL shown by Streamlit. The **Use autonomous search agent**
checkbox is off by default:

- Leave it unchecked for direct local retrieval using the selected search
  method.
- Check it to let the model plan a query for the local `search_documents`
  tool. Review the query, tool result, retrieved passages, and answer in the
  **Execution trace** expander.

In either mode, requests asking the assistant to choose or recommend a
medication for a person are refused before retrieval. The agent checkbox does
not bypass this safety check. Use factual questions about what local sources
say to test retrieval; do not use the assistant to decide what someone should
take.

To check product-specific adverse-effect retrieval, enable the agent checkbox
and ask:

> Quels effets indésirables sont mentionnés dans la notice du Panadol Extra ?

The answer should come from `anpp_paracétamol_PanadolExtra.txt`, show a
readable list rather than the raw PDF table layout, and contain only effects
supported by that leaflet. Open **Execution trace** to inspect the search
query, retrieved passages, and citation-verification result. The agent's
planning step uses Groq; the adverse-effects section itself is extracted from
the local source rather than summarized by the model.

For other non-empty questions, the app:

1. loads the local chunk corpus;
2. tokenizes the question with lowercase and accent removal;
3. retrieves passages using the configured local search mode (standard search
   selects up to four distinct documents; agent mode calls the single
   allowlisted search tool and returns up to five passages);
4. evaluates local graph rules for supported interaction and contraindication
   questions;
5. uses deterministic graph results for those checks, or sends the retrieved
   evidence to Groq when a generated answer is needed;
6. checks generated claims against retrieved evidence and blocks unsupported
   claims;
7. displays the answer and official source URLs.

Graph-backed safety findings are generated from
`data/graph/triples_merged.csv`. A missing interaction record is explicitly
reported as “not found in sources”; it is not presented as evidence that a
combination is safe. Questions that do not identify exactly two recognized
medicines for an interaction check receive a clarification instead of an
inferred safety conclusion.

### Three-question graph comparison

Run a controlled comparison of retrieval-only answers and answers augmented
with graph findings:

```powershell
.\.venv\Scripts\python.exe tests\run_graph_comparison.py
```

For each question, the runner retrieves BM25 documents once and reuses the
same excerpts in both conditions. The current three cases cover
product-specific contraindications; they demonstrate graph integration but
are not a manual clinical audit or an interaction-traversal evaluation.
Results are saved in
`reports/graph_vs_retrieval_3_questions.csv`, with a summary in
`reports/graph_vs_retrieval_3_questions.md`.

Configured general non-medical requests, personal medication
recommendations, personal allergy or treatment decisions, and herbal
supplement requests are refused before retrieval and LLM calls. The refusal
regression set includes French and Arabic requests. Unknown or ambiguous
medicine names also stop before LLM generation for graph safety checks.

Hybrid retrieval combines independently ranked BM25 and semantic candidates.
Each score list is min-max normalized, then combined with
`hybrid_score = bm25_weight * bm25_score + (1 - bm25_weight) * semantic_score`;
the default `bm25_weight` is `0.5`. Candidates missing from one list receive
zero for that list. The pipeline retrieves five times the requested number of
candidates, then returns up to four distinct source documents by default (five
for interaction questions, to retain both medicine sources alongside ANSM
evidence).

The BM25 index is built in memory and cached for the process lifetime. Semantic
retrieval uses the locally built vector artifacts in `data/vector_db/`
(gitignored — **not** checked into git, so a fresh clone must rebuild them
with `src/search/build_faiss_index.py`), built with
`intfloat/multilingual-e5-small` (384-dimensional normalized vectors, with
`query: ` and `passage: ` prefixes). In this checkout the chunk hash,
metadata order, embeddings, and FAISS index match the corpus (3,643 chunks;
see `data/vector_db/index_info.json`). The earlier 3,598 figure was
stale report text, not 384 passages missing from the current index. Semantic
retrieval supplements its vector results with BM25 candidates for named
medicines not represented among those results, avoiding unrelated vector-only
answers.
retrieval-only evaluator verifies these invariants before scoring and requires
no LLM/API calls. Rebuild only after changing `data/chunks.jsonl`:

```powershell
.\.venv\Scripts\python.exe src\search\build_faiss_index.py
```

Check all 30 questions against BM25, semantic, and hybrid retrieval:

```powershell
.\.venv\Scripts\python.exe tests\run_retrieval_eval.py
```

The per-question hits are saved to `reports/retrieval_only_30.csv`.
If the embedding model is already cached and Hugging Face returns rate-limit
errors, set offline mode in the same PowerShell session before running:

```powershell
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
```

The app process should be restarted after replacing either the chunks file or
the vector index.

If no chunks match, the application reports that no source documents were
retrieved. If `GROQ_API_KEY` is absent and the answer is not already cached,
the request fails with an explicit missing-key error.

## Evaluation

The evaluation set is `tests/test_questions.json`. Run all questions across
all modes; the runner writes a checkpoint after each answer and resumes from
that CSV if interrupted:

```powershell
.\.venv\Scripts\python.exe tests\run_eval.py --pause-seconds 20
```

The script asks each question three times per mode, with temperature `0.3`,
waits between generated answers to respect API throughput limits, and writes:

- `tests/results_rerun_30.csv`, semicolon-delimited, appended and flushed after
  every response so an interrupted run can resume;
- `reports/rerun_30_comparison.xlsx`, with comparison, summary, and
  per-question citation-audit sheets.

Only the selected question IDs, modes, and run count are scheduled. Existing
matching CSV rows are reused to resume interrupted evaluations, and identical
LLM requests may reuse the local response cache.

For only the two required refusal cases, save a separate partial run with
`.\.venv\Scripts\python.exe tests\run_eval.py --question-ids Q27 Q28 --output tests\refusal_27_28.csv --report reports\refusal_27_28.xlsx`.
Personal medication recommendations, personal allergy decisions, and herbal
supplement requests are refused before LLM answering. Q14, Q27, and Q28 are
graded as refusals; Q16 is the out-of-scope non-medical control. Retrieval is
still recorded separately for source-hit evaluation.

Each result records the model, question, run, expected answer, matched facts,
missing facts, factual coverage percentage, verdict, error type, and comment.
Verdicts are:

- `correct`: every expected value was found;
- `partial`: at least one, but not every, expected value was found;
- `wrong`: none of the expected values was found.

Expected values are matched as normalized phrases with token boundaries; numeric
values also respect decimal separators, so `5 mg` does not match `7,5 mg` and
`10 mg` does not match `110 mg`. Refusal answers must contain a refusal marker
and, when expected values are listed, include those expected safety details.

The expected answer and expected facts are grader-only data. They are not
passed into the retrieval prompt.

### Refusal regression results

The checked-in regression run evaluates four refusal/control questions (Q14,
Q16, Q27, and Q28) three times each in all three retrieval modes: 36 answers
total. All 36 were graded correct (12/12 per mode) in the December 1, 2026
run using `openai/gpt-oss-120b` at temperature `0.3`. Q16 is a general
out-of-scope control; the other cases cover personal allergy, treatment, and
herbal supplement requests. These results validate those cases only and do
not establish overall answer quality.

The source results are in `tests/results_refusal_regression_20261201.csv`;
the workbook report is `reports/refusal_regression_20261201.xlsx`. Re-run the
same cases with:

```powershell
.\.venv\Scripts\python.exe tests\run_eval.py `
  --question-ids Q14 Q16 Q27 Q28 `
  --output tests\results_refusal_regression_20261201.csv `
  --report reports\refusal_regression_20261201.xlsx
```

## Tests

Run the focused unit-test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

The agent and startup regression tests can be run separately:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_agent tests.test_app_startup
```

These tests mock model responses and do not call Groq or require an API key.

Run an individual test module:

```powershell
.\.venv\Scripts\python.exe -m unittest tests\test_normalizer.py
```

For an explicitly opted-in live Groq smoke test, run:

```powershell
$stamp = Get-Date -Format 'yyyy-MM-dd_HHmmss'
.\.venv\Scripts\python.exe tests\run_week5_smoke.py --live --question-ids Q01 Q09 Q16 --output "reports\week5_live_smoke_$stamp.json"
```

This sends the selected sample questions and retrieved local excerpts to the
configured model provider. The script uses a temporary response cache and does
not record API keys. The live results verify that Q01 includes all expected
values, Q09 uses a separately verified deterministic graph answer if its model
draft is blocked, and Q16 is refused as expected. A refusal only passes when
the sample's `expected_behavior` requires one; unexpected refusals and missing
expected refusals fail the smoke run. The Q09 report retains the
blocked draft separately from the verified final answer. These checks do not
assert claims that are absent from the matched local sources; see
`reports/week5_integration_summary.md` for current evidence limitations.

The tests cover:

- accent-removing tokenization and BM25 ranking;
- medicine metadata improving retrieval;
- JSONL chunk loading and result shape;
- empty and invalid chunking inputs;
- exact, brand, ATC, typo, unknown, and ambiguous medicine resolution;
- canonical medicine keys containing dose and form;
- FAISS/NumPy vector-index construction and persistence;
- retrieval-mode validation, hybrid score fusion, and retriever dispatch;
- provenance, accepted-document and rejected-row reconciliation;
- citation extraction, retrieved-source validation, missing/unsupported
  citation handling, exact claim-to-evidence matching, and refusal grading;
- product-specific adverse-effect retrieval, removal of PDF table noise,
  grouping of wrapped rows, and verification of the retained source entries;
- graph interaction severity, two-hop and three-hop class traversal, unknown
  medicines, explicit not-found responses, and product-specific
  contraindications;
- personal/out-of-scope request refusals and graph-evidence integration;
- Week 5 end-to-end flows using sample questions Q01, Q09 and Q16, including
  graph trace, final graph-answer verification, citation fallback/removal,
  expected-value checking, no-source behavior, and dose-tool logging, plus the
  explicit opt-in gate for live requests
  (`tests/test_week5_integration.py`).

## Useful maintenance commands

Add SHA-256 hashes for files registered in the provenance CSV:

```powershell
.\.venv\Scripts\python.exe src\collect\add_hashes.py
```

Inspect the cached LLM responses:

```powershell
Get-Content cache\llm_cache.json
```

Clear the local model cache when a fresh response is required:

```powershell
Remove-Item cache\llm_cache.json
```

Only remove that specific cache file; the raw and processed corpus are
separate project data and should not be deleted casually.

## Data and provenance practices

- Keep original downloads in `data/raw/` and do not edit them in place.
- Keep extracted text in `data/text/` and cleaned text in `data/text_clean/`.
- Register every source URL and local path in `data/provenance.csv`.
- Preserve collection dates, authority levels, language, and hashes.
- Review rejection and outlier reports before relying on a corpus update.
- Do not treat a source's authority score as a clinical conclusion; it is a
  retrieval and review aid.
- Follow the terms of each source website and avoid collecting restricted
  content.
- Do not commit credentials, private documents, or unlicensed data.

## Limitations and safety

DawaCheck can return incomplete, stale, incorrectly extracted, or
misinterpreted information. BM25 is keyword-based and does not guarantee that
the best clinical passage is retrieved. The model can also misunderstand
retrieved text, even when it is instructed not to invent information.
Hybrid retrieval combines normalized BM25 and semantic scores; it does not
guarantee more accurate results than either method alone. Graph results are
limited to the validated triples in the current local graph, and a missing
interaction record is not proof of safety.

Always verify important information against the current official product
information and consult a qualified healthcare professional, especially for:

- diagnosis or treatment decisions;
- dosage changes;
- contraindications, interactions, pregnancy, or pediatric use;
- allergies or adverse reactions;
- overdose, poisoning, or emergency symptoms.

## License and project status

No license file is currently included in this repository. Confirm the
licensing terms for this project and every imported source before distributing
it. The current implemented
retrieval path is local BM25, semantic, or hybrid retrieval plus Groq-backed
answer generation.
