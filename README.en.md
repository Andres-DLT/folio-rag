# Folio

[Open Folio](https://folio-rag-andres-dlt.streamlit.app/) · [Documentación en español](README.md) · [Portfolio](https://andres-dlt.github.io/?lang=en&q=folio-rag)

[![CI](https://github.com/Andres-DLT/folio-rag/actions/workflows/ci.yml/badge.svg)](https://github.com/Andres-DLT/folio-rag/actions/workflows/ci.yml)
[![Hit@1 on the test split](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FAndres-DLT%2Ffolio-rag%2Fmain%2Fevaluacion%2Fresultados.json&query=%24.insignia.hit1_prueba&label=Hit%401%20on%20test&color=2F6B57)](evaluacion/resultados.json)
![Python 3.12](https://img.shields.io/badge/python-3.12-2F6B57)
[![MIT license](https://img.shields.io/badge/license-MIT-2F6B57)](LICENSE)

Ask your PDFs questions and check every answer against the page it comes from.

Choose **Abrir los 4 PDF de ejemplo** and ask **¿Cada cuánto se voltea el compost?** (How often should the compost be turned?) In demo mode, look for **cada 14 días** (every 14 days) on **page 2**. Choose **Ver la página original** to see the highlighted passage in `manual_huerto.pdf` and verify that the interval refers to turning the compost. Then ask about a detail the PDF omits and check whether the app declines to answer.

![Folio walkthrough: opens the sample PDFs, answers with the quote and its page, shows the highlighted original page, abstains on an unanswerable question and opens the Quality page](docs/demo.gif)

Folio is a RAG (retrieval-augmented generation) app built with Python and Streamlit. The interface is in Spanish. It runs in two modes:

- **Demo**, with no keys and no cost: in-memory TF-IDF search. The answer is the verbatim quote of the best passage, with its page.
- **Cloud**, with OpenAI and Supabase: hybrid search in pgvector, model-based reranking and a written answer whose quotes the app verifies against the passage.

## What it does

- **Quote with page and section** for every answer, with the question's words highlighted.
- **Original PDF page**, cropped around the passage, with the quote underlined.
- **Abstains** when no passage answers the question, instead of presenting the closest one as the answer.
- **One-sentence answer** in demo mode, only when one sentence clearly stands out.
- **Extraction warnings**: pages without text, garbled text, or PDFs that need OCR or a password.
- **Conversation export** to Markdown, with quotes and pages.
- **Per-query trace**: time per stage and, in cloud mode, tokens and estimated cost.
- **Quality page** (Calidad) with the full evaluation, question by question.

In demo mode, the PDFs you upload aren't saved to disk or to a database: they live only in your session's memory and are discarded when you close the page. Only the four sample PDFs are shared between sessions. In cloud mode, the text is sent to OpenAI and stored in Supabase until you remove it from the library.

## Results

64 questions over four sample PDFs, in a fixed split: 37 development questions for tuning and 27 test questions that are never used to tune anything. The set includes paraphrases, synonyms, inflections, typos, questions in English and 12 questions the documents don't answer. Test-split results with k = 5:

| Engine | Hit@1 | Hit@3 | MRR | Confident errors | Correct abstention |
|---|---|---|---|---|---|
| **Character n-grams** (default) | **86%** (19/22) | 95% | 0.91 | **7%** (2/27) | 60% (3/5) |
| Exact words | 77% (17/22) | 86% | 0.83 | 7% (2/27) | 80% (4/5) |
| Mix of both | 86% (19/22) | 95% | 0.91 | 11% (3/27) | 60% (3/5) |

Hit@1 is the share of answerable questions whose correct page ranks first; its 95% Wilson confidence interval runs from 67% to 95%. A confident error is a wrong quote presented as the answer, the worst possible outcome. Continuous integration fails if test Hit@1 drops below 70%, if confident errors exceed 15%, or if `evaluacion/resultados.json` no longer matches the code.

## Architecture

```mermaid
flowchart TB
    pdf[/PDF/] --> ingest["Ingestion per page,<br/>repeated headers and<br/>footers removed, sections"]
    ingest --> tfidf
    ingest --> emb
    subgraph demo["Demo mode, no keys"]
        direction TB
        tfidf["Character n-gram<br/>TF-IDF"] --> rules["Confidence: threshold<br/>and margin against<br/>another page"]
    end
    subgraph cloud["Cloud mode, OpenAI + Supabase"]
        direction TB
        emb["Embeddings with<br/>document and section<br/>as context"] --> sb[("Supabase: pgvector<br/>and Spanish full-text")]
        sb --> search["Hybrid search with RRF<br/>and model reranking"]
        search --> answer["Answer with exact<br/>quotes, verified<br/>against the passage"]
    end
    rules --> ui["Streamlit interface:<br/>quote, original page,<br/>passages, trace, export"]
    answer --> ui
```

| Module | Responsibility |
|---|---|
| `folio/ingesta.py` | Reads the PDF with pypdf, removes repeated headers and footers, detects sections and chunks without crossing pages (1,000 characters, 160 overlap). |
| `folio/busqueda.py` | Local TF-IDF index with three engines and confidence rules. |
| `folio/nube.py` | Embeddings, hybrid search, reranking, structured answer and quote verification. |
| `folio/pagina.py` | Renders the page with pdfplumber and pypdfium2 and highlights the passage. |
| `folio/aislado.py` | Reads and renders each uploaded PDF in a separate process, with time and memory limits. |
| `folio/evaluacion.py`, `folio/juez.py` | Reproducible local evaluation and the LLM judge for cloud mode. |
| `paginas/` | The **Preguntar** (Ask) and **Calidad** (Quality) pages. |

## Decisions and lessons

- **Character n-grams instead of words.** With exact words, «voltear la composta» doesn't match «el compost se voltea». On the manual's 17 questions, Hit@1 rose from 53% (9) to 88% (15); on the test split, from 77% to 86%.
- **Thresholds that don't transfer.** The first thresholds were tuned on the three-page manual. With four documents they silenced 9 correct answers. Since then the development split includes questions from all four PDFs, thresholds are tuned only there, and a CI test checks that the code uses exactly the thresholds the tuning produces.
- **Confidence from the margin against another page.** Two near-identical chunks from the same page aren't ambiguity; two different pages with similar scores are. In that case the answer is marked as uncertain.
- **One sentence only when it stands out.** The first version of the one-sentence answer picked the wrong sentence 18% of the time. Now it appears only when the best sentence beats the runner-up by a relative margin, calibrated for 95% precision on the development split. On the test split it was shown 7 times, all 7 correct, covering 47% of the possible cases.
- **Hybrid search in cloud mode.** Embeddings often miss numbers, names and exact terms; Spanish full-text search finds them. Both lists are merged with reciprocal rank fusion (RRF) inside Postgres.
- **Quotes that get verified.** The model must copy the exact sentence that supports the answer. The app looks for it in the passage, ignoring accents and punctuation, and flags any quote it can't find.
- **Passages as data.** Passages are sent as JSON and the system instructions say to ignore any instruction inside them. A test PDF contains a malicious instruction, a `<script>` tag and dollar signs: the interface shows them as plain text, without running or rendering anything.
- **Compatible licenses.** The original page is drawn with pdfplumber and pypdfium2 instead of PyMuPDF, whose AGPL license doesn't fit an MIT project.
- **Isolated reading.** All Streamlit sessions share one process, so a PDF that hung the reader would stall the app for everyone. Each uploaded PDF is read in a separate process, with at most 30 seconds and 512 MiB of extra memory. A 300-page PDF is read in 1.4 s using about 55 MiB, and each session accepts up to 10 PDFs or 60 MB.
- **Measured accessibility.** Streamlit's secondary text uses 60% opacity and missed AA contrast. Today the main interface states pass axe-core with WCAG 2.2 AA, on desktop and mobile, in CI.

## Run locally

With Python 3.12:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
streamlit run app.py
```

Click **Abrir los 4 PDF de ejemplo** (open the 4 sample PDFs) and pick one of the suggested questions. To use your own documents, attach them with the **+** button in the question box (up to 15 MB and 300 pages per file, and 10 PDFs or 60 MB per session).

## Cloud mode with OpenAI and Supabase

1. Create a Supabase project and run `supabase.sql` in the SQL Editor. The script is idempotent: run it again to upgrade an earlier schema.
2. Copy `.env.example` to `.env` and set `OPENAI_API_KEY`, `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` (the server secret key). On Streamlit Community Cloud, add them as top-level keys in **Secrets**.
3. Restart the app. The header will show **OpenAI + Supabase**.

Keys are only used on the server. The database functions pin an empty `search_path` and only `service_role` can call them.

| Variable | Default | Purpose |
|---|---|---|
| `FOLIO_MODELO_CHAT` | `gpt-6-luna` | Model that rewrites, reranks and answers. |
| `FOLIO_MODELO_EMBEDDINGS` | `text-embedding-3-small` | Must produce 1,536-dimension vectors. |
| `FOLIO_ESFUERZO` | empty | `reasoning_effort` sent to the model, if it supports it. |
| `FOLIO_TEMPERATURA` | empty | Temperature; when empty, it isn't sent. |
| `FOLIO_REORDENAR` | `1` | `0` turns off model reranking. |
| `FOLIO_CANDIDATOS` | `20` | Hybrid-search candidates before reranking. |
| `FOLIO_PRECIO_ENTRADA`, `FOLIO_PRECIO_SALIDA` | `0.10`, `0.50` | USD per million tokens, to estimate each query's cost. |
| `FOLIO_MODELO_JUEZ` | the chat model | Model that grades answers in the cloud-mode evaluation. |

The model is configurable because OpenAI retires `gpt-4o-mini`, the first version's model, on January 14, 2027. If you change the embeddings model, clear the index with `select public.folio_purgar(0);` so documents get indexed again.

To delete anything older than 30 days automatically, enable the pg_cron extension and schedule:

```sql
select cron.schedule('folio-purgar', '0 4 * * *', $$select public.folio_purgar(30)$$);
```

## Tests and evaluation

```bash
python -m pip install -r requirements-dev.txt
ruff check . && mypy && pytest           # lint, types and 84 tests, including the UI through AppTest
python -m folio.evaluacion               # results table per engine and split
python -m folio.evaluacion --verificar   # what CI runs
```

The browser and SQL schema tests use Node 22:

```bash
python -m playwright install chromium
(cd tests && npm ci && npm run test:sql)  # the Supabase schema against PGlite with pgvector
pytest -m e2e                             # Chromium on desktop and mobile, with an axe-core audit
```

If you change the engine or the questions, `python -m folio.evaluacion --ajustar` prints the thresholds the development split produces and `--guardar` updates `evaluacion/resultados.json`. The Hit@1 badge reads that file.

The **CI** GitHub Actions workflow runs on every push to `main` and on every pull request: lint, types, tests, evaluation, SQL schema and browser. The **Juez LLM** workflow is started by hand with the cloud-mode secrets: it answers the 64 questions plus 3 prompt-injection cases, and a judge model grades correctness and faithfulness. To measure the judge itself, label `evaluacion/etiquetas_humanas.csv` and run `python -m folio.juez --acuerdo`, which computes agreement and Cohen's kappa.

The sample PDFs are fictional and are generated with `python ejemplos/generar_ejemplos.py`.

## License

MIT © Andres De La Torre F. The Literata font is distributed under the SIL Open Font License (`static/OFL-Literata.txt`).
