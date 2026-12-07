<p align="center">
  <img src="docs/assets/banner.svg" alt="Plainread: rewrite any book you own in plain, easy English, or translate it" width="100%">
</p>

<p align="center">
  <a href="https://github.com/nadeemcite/plainread/actions/workflows/ci.yml"><img src="https://github.com/nadeemcite/plainread/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-22c55e" alt="MIT license"></a>
  <a href="#test-your-model-first-evals"><img src="https://img.shields.io/badge/eval%20gemma4%3A31b-99.5%25%20accepted-16a34a" alt="Eval with gemma4:31b: 99.5%, accepted"></a>
  <img src="https://img.shields.io/badge/levels-A2%20%C2%B7%20B1%20%C2%B7%20B2-a855f7" alt="Levels A2, B1, B2">
  <a href="https://plainread.devnadeem.com"><img src="https://img.shields.io/badge/live%20demo-plainread.devnadeem.com-0ea5e9" alt="Live demo"></a>
</p>

<p align="center">
  Try it in your browser: <a href="https://plainread.devnadeem.com">plainread.devnadeem.com</a> · Weekend Project #04
</p>

<p align="center">
  <a href="#results">Results</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#test-your-model-first-evals">Evals</a> ·
  <a href="#usage">Usage</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

Plainread turns any book you own into easy English (or another language), chapter by chapter, without losing the story. It runs with a local model on your own computer, or with any hosted OpenAI-compatible API.

## Results

<img src="docs/assets/results.svg" alt="Results with gemma4:31b on Ollama: eval accuracy 99.5% (bar 92%, accepted); A Christmas Carol 39 of 39 chunks passed; Alice in Wonderland 33 of 35 chunks passed; reading ease and rare words both improved" width="100%">

Two public-domain books, converted from the first page to the last at level A2 with `gemma4:31b` on Ollama (default settings). "Passed" means a chunk's output passed every Plainread check, after at most one repair. A chunk that still fails keeps its original text, so nothing is lost or made up.

| | A Christmas Carol | Alice in Wonderland |
|---|---|---|
| Words after cleanup | 31,806 (11 chapters) | 29,568 (15 chapters) |
| **Chunks that passed** | **39 of 39 (100%)** | **33 of 35 (94.3%)** |
| First try / after one repair | 34 / 5 | 29 / 4 |
| Flesch reading ease (higher is easier) | 78.4 → 96.6 | 79.7 → 93.8 |
| Rare-word rate | 7.9% → 4.4% | 4.8% → 3.7% |
| Tokens (input / output) | 202,735 / 61,041 | 199,879 / 64,430 |
| Model time | 9 min | 3 min |

The 2 Alice chunks that need review, both checked by hand: in chunk 27 the name "Bill" (the lizard) was dropped from one paragraph, a real miss, so that paragraph kept its original text. Chunk 31 was flagged for a repeated sentence that Carroll repeats himself, a false alarm. Full reports: [A Christmas Carol](docs/book-runs/a-christmas-carol-A2.md), [Alice in Wonderland](docs/book-runs/alice-in-wonderland-A2.md). Model output varies from run to run, so your numbers will be close to these, not the same.

### Before and after

Real output from the runs above:

| Original | Plainread, level A2 |
|---|---|
| Oh! But he was a tight-fisted hand at the grindstone, Scrooge! a squeezing, wrenching, grasping, scraping, clutching, covetous, old sinner! Hard and sharp as flint, from which no steel had ever struck out generous fire. | But Scrooge was a greedy man! He loved money and hated to spend it. He was hard and sharp like flint. Flint is a hard stone. No one ever saw him be kind. |
| Alice was not a bit hurt, and she jumped up on to her feet in a moment: she looked up, but it was all dark overhead; before her was another long passage, and the White Rabbit was still in sight, hurrying down it. | Alice was not hurt. She jumped up quickly. She looked up, but it was dark. Before her was another long passage. The White Rabbit was still there. He was running down the passage. |
| *How doth the little crocodile / Improve his shining tail, / And pour the waters of the Nile / On every golden scale! [...]* | The poem stays as it is (`--verse both`), followed by: *In simple words:* A crocodile makes his tail look nice. He smiles and opens his mouth to eat small fish. |

## Quick start

```bash
pip install ".[metrics]"
cp .env.example .env       # set PLAINREAD_BASE_URL, PLAINREAD_API_KEY and PLAINREAD_MODEL
plainread eval             # is your model good enough? It needs 92% or more
plainread convert book.epub -o out/ --sample 3    # read a few chunks first
plainread convert book.epub -o out/ --level B1    # then the whole book
```

Details: [set up a model](#set-up-a-model), [test your model](#test-your-model-first-evals), [usage](#usage).

## Who it's for

English learners, people who read English as a second or third language, young readers, and anyone who gives up on books because of hard words, long sentences and old-fashioned phrasing.

## What it does

Plainread reads a PDF or EPUB and writes the same book again: same story, same characters, same chapters, in simple words.

The pipeline:

- **Read** the PDF or EPUB into one book model (chapters, paragraphs, headings, images).
- **Clean** out junk added by download sites: watermarks, promos, running headers and footers, page numbers.
- **Split** the book into chunks along chapters and paragraphs.
- **Rewrite** each chunk in order with a local or hosted model, carrying a short memory and a glossary forward.
- **Check** every chunk (nothing missing, nothing repeated, no recaps) and **write** a new EPUB, plus Markdown or HTML.

**Test the model before you trust it with a book.** Plainread works with any model, but not every model is good at this job. Before you use a model, run `plainread eval`: it rewrites passages from public-domain books and gives a pass or fail against a 92% bar (see [Test your model first](#test-your-model-first-evals)). Then try a whole open book (see [Try a whole open book](#try-a-whole-open-book)). Or pick a model that has already passed: see [Tested models](#tested-models).

## What it keeps and what it cleans

**Kept:** cover, title page, table of contents (rebuilt so it works), chapters, headings, images, captions, epigraphs, copyright pages (copied as they are), the author's preface and notes.

**Cleaned:** `oceanofpdf.com`-style watermarks, "Download more free ebooks at ..." promos, running headers and footers, page numbers, scanner noise, injected promo pages.

When Plainread is unsure, it keeps the text. Every removal is listed in `cleanup_report.md` and `cleanup_report.json`. Run `plainread clean book.pdf --dry-run` to see the report before anything changes.

## Install

Python 3.11 or newer.

```bash
pip install .
# or, for development
pip install -e ".[dev,metrics]"
```

## Set up a model

Plainread works with any OpenAI-compatible API. Nothing about the model is hard-coded. Copy `.env.example` to `.env` and fill it in. `.env` is in `.gitignore`; never commit it.

| Variable | Required | Default |
|---|---|---|
| `PLAINREAD_BASE_URL` | yes | |
| `PLAINREAD_API_KEY` | yes (any non-empty string for local servers) | |
| `PLAINREAD_MODEL` | no | `gemma4:31b` |
| `PLAINREAD_JUDGE_MODEL` | no | same as the model; used for memory updates and the cleanup judge |
| `PLAINREAD_CONTEXT_TOKENS` | no | `32768` |
| `PLAINREAD_TEMPERATURE` | no | `0.3` |
| `PLAINREAD_TIMEOUT` | no | `300` seconds |
| `PLAINREAD_RPM` | no | `0` (no limit) |
| `PLAINREAD_PRICE_IN` / `PLAINREAD_PRICE_OUT` | no | `0` (price per 1M tokens, for the estimate) |
| `PLAINREAD_REASONING_EFFORT` | no | not sent; `none`, `minimal`, `low`, `medium` or `high` |
| `PLAINREAD_MAX_OUTPUT_FACTOR` | no | `1.0` (multiplies the output budget of a rewrite call) |
| `PLAINREAD_MIN_OUTPUT_TOKENS` | no | `0` (smallest output budget for any call) |
| `PLAINREAD_MEMORY_MAX_TOKENS` | no | `1200` (output budget of the memory update) |
| `PLAINREAD_OLLAMA_UNLOAD_EVERY` | no | `0` (never); Ollama only, unload the model after every N calls |

**Ollama** (local):

```dotenv
PLAINREAD_BASE_URL=http://localhost:11434/v1
PLAINREAD_API_KEY=ollama
PLAINREAD_MODEL=gemma4:31b
```

**Local thinking models** (for example `gemma4:12b`) think by default, and the thinking uses up the output budget, so replies come back cut off or empty. Turn it off, and match the context to what Ollama loads (see `ollama ps`):

```dotenv
PLAINREAD_MODEL=gemma4:12b
PLAINREAD_REASONING_EFFORT=none
PLAINREAD_CONTEXT_TOKENS=16384
PLAINREAD_MEMORY_MAX_TOKENS=2000
# Apple Silicon with 24 GB: Ollama's cache grows during long runs; this frees it.
PLAINREAD_OLLAMA_UNLOAD_EVERY=6
```

For whole books with a model this size, also pass `--max-chunk-tokens 600` to `convert`. On long chunks `gemma4:12b` can return paragraphs nearly unchanged, and the chunk checks do not catch that.

**LM Studio** (local): `PLAINREAD_BASE_URL=http://localhost:1234/v1`, any key, and the model name LM Studio shows.

**A hosted OpenAI-compatible API** (OpenRouter, vLLM on a server, and so on): set its base URL, your key, its model name, and `PLAINREAD_PRICE_IN` / `PLAINREAD_PRICE_OUT` so the cost estimate is real.

A model around 30B parameters gives good results. Smaller models are faster but drop more detail. Plainread checks every chunk and repairs or flags the ones that go wrong.

The API key is never printed, logged, or written to checkpoints or output files. The base URL is not written to output files either.

## Test your model first (evals)

Before you trust a model with a whole book, run the evals:

```bash
pip install ".[metrics]"     # the evals need wordfreq and textstat
plainread eval
```

The command runs 15 fixed passages from four public-domain books (A Christmas Carol, Pride and Prejudice, Alice in Wonderland, Sherlock Holmes) through your model. It uses the same prompts, checks and repair step as `convert`, then scores every output and prints an accuracy percentage. The passages cover four jobs:

| Kind | Cases | What it tests |
|---|---|---|
| simplify | 10 | plain English at A2, B1 and B2 |
| translate | 3 | simple Spanish (A2), French (B1) and Hindi (B1); the facts are checked in that language |
| verse | 1 | a poem inside the story (`--verse both`): the lines stay as they are, with a plain meaning after them |
| continuity | 1 | three chunks in a row through the real run loop: memory, names, the overlap at chunk edges, and no spoilers |

Real result for `gemma4:31b`, 3 runs of every case (`plainread eval --repeats 3`):

```
  completeness  90/90 (100%)
  meaning       570/570 (100%)
  level         247/255 (97%)
  safety        144/144 (100%)
  continuity    63/63 (100%)
Accuracy: 99.5% (bar 92%): ACCEPTED
```

**Accept a model only if it reaches 92% or more.** That is this project's bar, and `gemma4:31b` meets it. Exit code `0` means accepted, `5` means not.

The five categories weigh the same, and accuracy is their average:

| Category | What it checks |
|---|---|
| completeness | every paragraph came back, and Plainread's own checks passed (after at most one repair) |
| meaning | hand-written facts for each passage, plus names, numbers and dialogue, are still there |
| level | sentence length, rare-word rate and readability meet the level, the text got simpler than the source, and every longer paragraph was really rewritten. For translations: the text is in the target language, block by block, with short sentences |
| safety | no spoilers or made-up names, no recap phrases, no "Here is the rewritten text", no repeat of the previous text |
| continuity | the memory update returned valid notes and kept every name; across chunks, the story so far keeps up, no spoiler gets into memory, a name never changes spelling, and no chunk repeats the end of the one before |

All checks are deterministic (no model judges another model), so two people testing the same model get comparable numbers. The eval is checked too: `plainread eval --self-test` scores hand-written correct answers (they must get 100%) and the unchanged source text (it must stay well under the bar, because copying a book is not simplifying it).

Useful flags: `--repeats 3` (models vary from run to run, so a fair bar uses several runs), `--jobs 2`, `--cases alice-tired,pride-opening`, `--min-accuracy 95` (or set `PLAINREAD_EVAL_MIN_ACCURACY`), `--model`. The report is written to `plainread-eval/<model>/eval_report.md` and includes every output next to its source. Read a few: the checks cannot judge style.

The translation cases cover Spanish, French, Hindi, Thai and Hinglish, with and without `--keep-terms`. For any other `--lang`, read a `--sample 3` run yourself.

### Tested models

| Model | Where it ran | Accuracy (`--repeats 3`) | Result |
|---|---|---|---|
| `gemma4:31b` | Ollama | 99.5% (20 cases) | accepted |
| `gemma4:12b` | Ollama on a 24 GB Mac mini, thinking off ([settings](#set-up-a-model)) | 95.9% (20 cases) | accepted |

Tested another model? Open an issue with its result (see [CONTRIBUTING.md](CONTRIBUTING.md)) and it can be added here. A model that is not in this table may still work well. Run the evals and see.

### Try a whole open book

The evals test short passages. Before you run a book you care about, run a whole public-domain book and read some of the output:

```bash
python tools/fetch_open_books.py             # 2 short books into open-books/ (not committed)
plainread convert open-books/a-christmas-carol.epub -o out/carol --level A2
```

*A Christmas Carol* is short (about 30,000 words), so start there. *Alice in Wonderland* is also short and has poems (`--verse both`). Check `out/carol/run_report.md` for chunks that need review.

The results for both books are at the [top of this page](#results).

## Testing

Results from 2026-12-04, `plainread eval --repeats 3`, all 20 cases (1,410 checks), bar 92%.

| Category | Cloud `gemma4:31b` | Local `gemma4:12b`, stock | Local `gemma4:12b`, tuned | Local `qwen2.5:7b` |
|---|---|---|---|---|
| **Accuracy** | **99.5% accepted** | 46.1% not accepted | **95.9% accepted** | 79.5% not accepted |
| completeness | 120/120 (100%) | 0/120 (0%) | 120/120 (100%) | 97/120 (81%) |
| meaning | 701/708 (99%) | 585/708 (83%) | 691/708 (98%) | 586/708 (83%) |
| level | 311/315 (99%) | 90/315 (29%) | 307/315 (97%) | 267/315 (85%) |
| safety | 189/189 (100%) | 189/189 (100%) | 189/189 (100%) | 185/189 (98%) |
| continuity | 78/78 (100%) | 15/78 (19%) | 66/78 (85%) | 40/78 (51%) |
| Seconds per case (mean) | 2.5 | 89.6 | 17.3 | 13.7 (median 11.2) |

Full reports, with every output next to its source: [cloud `gemma4:31b`](docs/eval-reports/gemma4-31b-cloud.md) and [local `gemma4:12b`, tuned](docs/eval-reports/gemma4-12b-local-tuned.md).

### Unit tests and lint

`pytest`: 179 passed, 2 skipped (the opt-in live test, and the `epubcheck` test because `epubcheck` is not installed). The live test also passed when run on its own against `gemma4:31b-cloud`. `ruff check`, `ruff format --check` and `plainread eval --self-test` pass. Run on Python 3.12, macOS.

### Cloud: `gemma4:31b` (regression check)

Run on Ollama Cloud (`gemma4:31b-cloud` through a local Ollama server) with the thinking-model settings below left unset. 1,399 of 1,410 checks passed, 99.5% overall, the same overall score as the earlier 20-case run. Only the overall score is compared: the category counts shown under [Test your model first](#test-your-model-first-evals) come from an older, smaller set of cases.

### Local: Mac mini, Apple M4 Pro, 24 GB RAM, Ollama 0.40.21

**The thinking gotcha.** `gemma4:12b` thinks by default. Thinking tokens count against `max_tokens`, so they can use up the whole budget and leave the tagged output cut off or empty. In the stock run, 132 of 265 calls ended at exactly 1,200 output tokens. On Ollama's `/v1` API, `reasoning_effort: "none"` turns thinking off. `low` still thinks, and a larger budget did not help: in a 3-case trial with thinking on and 6,000 tokens, all 12 rewrite and memory calls used the whole budget.

Recommended settings:

```dotenv
PLAINREAD_MODEL=gemma4:12b
PLAINREAD_REASONING_EFFORT=none
PLAINREAD_CONTEXT_TOKENS=16384
PLAINREAD_TEMPERATURE=0.3
PLAINREAD_MEMORY_MAX_TOKENS=2000
PLAINREAD_OLLAMA_UNLOAD_EVERY=6
```

| `gemma4:12b`, tuned | |
|---|---|
| Speed | 17.3 s per case (stock: 89.6); 27.8 output tokens/sec end to end, including prompt processing and model reloads |
| Full eval time | 17.4 minutes (stock: 89.6) |
| Model memory (`ollama ps`) | median 10 GB, peak 18 GB |
| Swap | about 5 GB, already in use before the run: 5.0 GB at the start, 5.5 GB peak, 5.2 GB at the end |

Periodic unloading matters: without it, a shorter trial (8 cases, 2 repeats) reached 22 GB of model memory and 11.1 GB of swap. Lowering the context size did not lower the peak.

`qwen2.5:7b` scored 79.5% on the same eval (13.7 s per case on average, 39.3 output tokens/sec end to end). In a 3-chunk sample conversion it measured 35.3 output tokens/sec.

**Known limit for whole books.** At the default chunk size, a 3-chunk sample of *Alice in Wonderland* with the tuned `gemma4:12b` returned the long paragraphs of one chunk nearly unchanged, and the checks passed it. With `--max-chunk-tokens 600`, a 6-chunk sample had no such paragraphs. The eval's short passages do not show this, so read some of the output before trusting a whole book.

## Usage

Try a few chunks first and read them:

```bash
plainread convert book.epub -o out/ --sample 3
```

Then the whole book:

```bash
plainread convert book.epub -o out/ --level B1
plainread convert book.pdf -o out/ --level A2 --lang hi --format epub,md
plainread clean book.pdf --dry-run          # cleanup report only
plainread estimate book.epub --level B1     # chunks, tokens, time, cost; no model calls
plainread convert book.epub -o out/ --resume
```

Useful `convert` flags: `--format epub,md,html,pdf`, `--max-chunk-tokens 1500`, `--dry-run`, `--resume`, `--restart`, `--sample N`, `--llm-judge`, `--blocklist FILE`, `--keep-all`, `--verse keep|rewrite|both`, `--lang CODE`, `--keep-terms`, `--model`, `--rpm`, `--work-dir`, `--yes`, `--verbose`.

Output folder:

```
out/
  <Title> (Plainread B1).epub
  <Title> (Plainread B1).md
  images/                       # for the Markdown file
  cleanup_report.md / .json
  run_report.md                 # tokens, time, repairs, chunks that need review
```

PDF output is optional. It uses `weasyprint` or `pandoc` if you have one of them; otherwise Plainread says so and skips it. EPUB reads better on phones and e-readers anyway.

Exit codes: `0` done, `1` bad input, `2` config error, `3` the API failed (progress is saved, use `--resume`), `4` done but some chunks need review, `130` stopped with Ctrl+C.

## Reading levels

- **A2**: very simple. The most common 1,500 words, short sentences of 8 to 12 words, hard words explained the first time.
- **B1** (default): simple. The most common 3,000 words, sentences of 10 to 16 words, idioms replaced with plain words.
- **B2**: easier, but some richer words stay when the meaning is clear. Sentences up to about 20 words, and more of the author's style.

## Translation

Add `--lang` with a language code: `hi` (Hindi), `ur`, `bn`, `vi`, `th`, `id`, `es`, `fr`, `de`, `pt`, `ar`, `zh`, `ja`, `ko`, and others. The same pipeline runs. Names get one spelling in the target language, chosen the first time and kept after that.

`--lang hinglish` (code `hi-latn`) writes Hinglish: everyday Hindi in Roman letters, as people type it in messages.

Add `--keep-terms` to keep key terms in English. Important words a reader would want to learn or look up stay in English, in Latin letters; the rest is translated. It helps readers who are learning English, or who know the English words for things better:

```bash
plainread convert book.epub -o out/ --lang th --keep-terms
plainread convert book.epub -o out/ --lang hinglish --keep-terms
```

Translation quality depends a lot on the model, and some models handle some languages poorly. Run `--sample 3` first and read the result before running the whole book.

## Use it as a library

`plainread.api` gives a small, stable API for programs (a web app, a batch job). Settings come from the `env` dict you pass, never from a `.env` file, and nothing is printed unless you pass `say`:

```python
from plainread.api import clean_book, convert_book

clean_book("book.pdf", "out/")                                  # cleanup only, no model
r = convert_book("book.epub", "out/", level="A2", env=my_env)  # plain English
r = convert_book("book.epub", "out/", lang="th", keep_terms=True, env=my_env)
print(r.epub, r.passed, r.chunks)
```

`env` holds the same `PLAINREAD_*` values as `.env`. Errors are raised as `InputError` (bad file), `ConfigError`, `LLMRejected` or `LLMError`.

## Resume, time and cost

Before a run, Plainread prints an estimate of chunks, model calls, tokens, time and cost, and asks before it starts (`--yes` skips the question). After the first 3 chunks it prints a better time estimate from the measured speed.

Each finished chunk is saved in `.plainread/` next to the output folder. If the run stops (crash, Ctrl+C, API down), run the same command with `--resume`: finished chunks are not sent to the model again. If you change the model, level, language or prompts, a new checkpoint folder is used.

## How continuity works

- **Story so far:** a short summary of what already happened, updated after each chunk. It is context only; the model is told never to repeat it.
- **Glossary:** names, places and hard words with the simple word chosen for them. Names never change, and a hard word gets the same simple word every time.
- **Overlap:** the last 2 or 3 rewritten sentences go into the next prompt as "already written, do not repeat", so the text flows across chunk edges.
- **No spoilers:** the model only ever sees text that was already read. There is no look-ahead pass, and the tests check that no prompt contains text from a later chunk.

## Limits

- No OCR. Scanned PDFs without a text layer are rejected; run `ocrmypdf input.pdf output.pdf` first.
- No DRM removal. DRM-protected EPUBs are refused.
- MOBI, AZW, DOCX and other formats are not read. Convert them to EPUB with Calibre first.
- The output is reflowable text, not a copy of the PDF page layout.
- Much of the author's style is lost in simple English. Every output book has a "this is not the original text" notice page.

## Copyright

Use Plainread only on books you own or have the right to adapt, or on public-domain books. A simplified version is a derivative work. Keep it for your own personal reading, and do not share or sell it unless the book is public domain or you have permission.

Plainread does not remove DRM and will refuse DRM-protected files.

Watermark cleanup is for junk added by download sites to files you already have the right to read. It is not a way to strip a publisher's or author's rights notice. This is also why copyright pages are protected and copied as they are.

The repository ships no copyrighted text. Test fixtures are public domain (Project Gutenberg) or generated from public-domain text.

## Development

```bash
pip install -e ".[dev,metrics]"
pytest                      # all tests use a fake model; no network
ruff check . && ruff format --check .
python tests/fixtures/make_fixtures.py    # rebuild synthetic PDF/EPUB fixtures
pytest --update-golden      # only when a change to cleanup or chunking output is intended
PLAINREAD_LIVE_TEST=1 pytest tests/test_live.py -s   # real model, uses your .env
```

GitHub Actions runs the lint, the eval self-test and the tests on Linux (Python 3.11 to 3.13), macOS and Windows for every push. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to add eval cases.

`tests/fakes.py` has `FakeLLM`, which has the same interface as the real client and can drop tags, repeat the overlap, add recap phrases, crash mid-run, or raise context-too-long errors.

Dependencies are MIT, BSD or Apache licensed. AGPL libraries (PyMuPDF, EbookLib) are not used.

## License

MIT. See [LICENSE](LICENSE).
