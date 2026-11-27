# Plainread: Build Plan

This is the full build plan for **Plainread**, an open-source command line tool. It takes a PDF or EPUB book and rewrites it in plain, easy English that uses common words. You can also ask it to translate the book into another language.

This file is written for an AI coding agent. It tells you what to build, in what order, and how to check it works. Follow it in order. Where this plan makes a decision, keep it unless it is clearly broken. If you have to change something, write down what you changed and why in `NOTES.md`.

---

## 1. What Plainread is

Plenty of people want to read English books but get stuck on hard words, long sentences and old-fashioned phrasing. That includes English learners, people who read English as a second or third language, and young readers. Plainread gives them the same book, with the same story, the same characters and the same chapters, written in simple words.

The basic flow:

```
book.pdf / book.epub
   -> read into a structured book model
   -> clean out junk (ads, watermarks, headers, page numbers)
   -> split into chunks along chapters and paragraphs
   -> rewrite each chunk in order, carrying memory forward
   -> check each chunk (nothing missing, nothing repeated)
   -> write a new book (EPUB, plus Markdown/HTML)
```

### 1.1 Goals

- Take a PDF or EPUB path and produce a readable simplified book.
- Let the user pick a reading level: `A2`, `B1` (default) or `B2` (CEFR levels).
- Keep the meaning, the order of events, every character and every important detail.
- Keep the book's structure: cover, title page, table of contents, chapters, headings, images, epigraphs and captions.
- Remove junk that was pushed into the book, such as `oceanofpdf.com` watermarks, download-site promos, running headers and footers, page numbers and scanner noise.
- Show exactly what cleanup would remove before anything is removed (dry run and report).
- Rewrite in chunks while keeping continuity: no repeated text at chunk edges, no recaps, and no spoilers.
- Translate into a target language, as an option, using the same pipeline.
- Work with any OpenAI-compatible API. The first target is `gemma4:31b`. Nothing about the model, URL or key is hard-coded.
- Resume after a crash or a stop without paying again for chunks that are already done.
- Print a time and cost estimate before the long run starts.

### 1.2 Non-goals (for this version)

- No OCR. If a PDF is only scanned images with no text layer, Plainread stops and tells the user to run OCR first (for example with `ocrmypdf`).
- No GUI or web app. CLI only.
- No exact copy of the original PDF page layout. The output is reflowable text.
- No support for MOBI, AZW, DOCX or other formats. The user can convert those to EPUB with Calibre first.
- No DRM removal of any kind. Encrypted EPUBs are rejected with a clear message.
- No parallel processing across chunks by default. Continuity needs chunks in order (see section 7).
- No bundled books. The repo ships no copyrighted text.

---

## 2. Tech stack

- **Python 3.11+**, packaged with `pyproject.toml`. Use `uv` for local dev if it is available, plain `pip` must also work.
- **CLI:** `typer` (MIT).
- **Progress and output:** `rich` (MIT).
- **LLM client:** the official `openai` Python package (Apache 2.0) with a custom `base_url`. This works with Ollama, vLLM, LM Studio, llama.cpp server, OpenRouter and similar.
- **PDF reading:** `pdfplumber` (MIT, built on `pdfminer.six`). It gives each character's position, which header and footer detection needs. Use `pypdf` (BSD) to extract images and the outline (bookmarks).
- **EPUB reading and writing:** write our own small reader and writer with `zipfile` + `lxml` (BSD). EPUB is a zip of XHTML files with an OPF manifest, so this is not much code.
- **Env loading:** `python-dotenv` (BSD).
- **Tests:** `pytest`. Use `reportlab` (BSD) only in tests, to generate synthetic PDF fixtures.
- **Optional quality metrics:** `wordfreq` (rare-word rate) and `textstat` (readability scores). Put these in an optional `[metrics]` extra.
- **Lint and format:** `ruff`.

**Licence note:** the project is MIT. Avoid AGPL dependencies such as PyMuPDF and EbookLib in the core install, because they would put AGPL terms on anyone who ships the tool. If PyMuPDF is ever added for better PDF parsing, it must be an optional extra (`plainread[pymupdf]`), and the README must say that extra is AGPL.

---

## 3. Configuration and secrets

Everything about the model comes from environment variables. You can also put these in a local `.env` file. The repo contains **only** `.env.example`. `.env` goes in `.gitignore` from the very first commit.

| Variable | Required | Default | Meaning |
|---|---|---|---|
| `PLAINREAD_BASE_URL` | yes | none | OpenAI-compatible base URL, for example `http://localhost:11434/v1` |
| `PLAINREAD_API_KEY` | yes | none | API key. Local servers that ignore keys can use any non-empty string |
| `PLAINREAD_MODEL` | no | `gemma4:31b` | Model name sent to the API |
| `PLAINREAD_JUDGE_MODEL` | no | same as `PLAINREAD_MODEL` | Model for the cleanup judge and memory updates, if you want a smaller one |
| `PLAINREAD_CONTEXT_TOKENS` | no | `32768` | Context window of the model, used to size prompts |
| `PLAINREAD_TEMPERATURE` | no | `0.3` | Sampling temperature for rewrites |
| `PLAINREAD_TIMEOUT` | no | `300` | Seconds per request |
| `PLAINREAD_RPM` | no | `0` (no limit) | Max requests per minute |
| `PLAINREAD_PRICE_IN` | no | `0` | Price per 1M input tokens, used for the cost estimate |
| `PLAINREAD_PRICE_OUT` | no | `0` | Price per 1M output tokens |

`.env.example`:

```dotenv
# Copy to .env and fill in. Never commit .env.
PLAINREAD_BASE_URL=http://localhost:11434/v1
PLAINREAD_API_KEY=changeme
PLAINREAD_MODEL=gemma4:31b
# PLAINREAD_CONTEXT_TOKENS=32768
# PLAINREAD_TEMPERATURE=0.3
# PLAINREAD_RPM=0
# PLAINREAD_PRICE_IN=0
# PLAINREAD_PRICE_OUT=0
```

Rules:

- CLI flags override env vars, and env vars override defaults.
- The API key is never printed, never logged, never written into checkpoints and never put in output files. The debug log shows `PLAINREAD_API_KEY=***set***`.
- Output metadata may include the model name, but never the base URL, because it can expose a private host.

---

## 4. CLI

There are three subcommands.

```bash
# Full run: clean, chunk, rewrite, write outputs
plainread convert book.epub -o out/ --level B1

# Translate into Hindi at A2 level, EPUB and Markdown output
plainread convert book.pdf -o out/ --level A2 --lang hi --format epub,md

# Cleanup only: show what would be removed, change nothing
plainread clean book.pdf --dry-run

# Estimate chunks, tokens, time and cost without calling the model
plainread estimate book.epub --level B1

# Try the first 3 chunks to check quality before a full run
plainread convert book.epub -o out/ --sample 3

# Continue a stopped run
plainread convert book.epub -o out/ --resume
```

### 4.1 Flags for `convert`

| Flag | Default | Meaning |
|---|---|---|
| `INPUT` | | Path to `.pdf` or `.epub` |
| `-o, --out DIR` | `./plainread-out/<book-slug>/` | Output folder |
| `--level A2\|B1\|B2` | `B1` | Target reading level |
| `--lang CODE` | none (English) | Target language as an ISO 639-1 code, for example `hi`, `vi`, `es`. Without it, output is plain English |
| `--format LIST` | `epub,md` | Any of `epub`, `md`, `html`, `pdf` |
| `--max-chunk-tokens N` | `1500` | Largest source chunk, in estimated tokens |
| `--dry-run` | off | Run read, cleanup and chunking, write the report and estimate, make no LLM calls |
| `--resume` | off | Reuse finished chunks from the checkpoint folder |
| `--restart` | off | Ignore and replace an existing checkpoint |
| `--sample N` | off | Only process the first N chunks, then write a sample output |
| `--llm-judge` | off | Ask the model about cleanup cases that the rules cannot decide |
| `--blocklist FILE` | none | Extra blocklist patterns, added to the built-in list |
| `--keep-all` | off | Turn off cleanup removals. Unicode and hyphen fixes still run |
| `--verse keep\|rewrite\|both` | `both` | How to handle poems and songs (see 8.4) |
| `--model NAME` | env | Override `PLAINREAD_MODEL` |
| `--rpm N` | env | Override the rate limit |
| `--yes` | off | Skip the "start the run?" confirmation after the estimate |
| `--verbose` | off | Debug logging |

`clean` takes `INPUT`, `--dry-run`, `--llm-judge`, `--blocklist`, `--keep-all` and `-o`. Without `--dry-run`, it writes the cleaned book as EPUB and Markdown with no rewriting, so the user can check cleanup on its own.

`estimate` takes `INPUT`, `--level`, `--lang` and `--max-chunk-tokens`.

### 4.2 Exit codes

- `0`: success.
- `1`: bad input (missing file, unsupported format, DRM, scanned PDF with no text).
- `2`: config error (missing env var, bad flag).
- `3`: the API failed after all retries. A checkpoint is saved, and the message tells the user to rerun with `--resume`.
- `4`: finished, but some chunks were flagged `needs_review` (see 9). Output is still written.

---

## 5. Architecture and module layout

```
plainread/
  pyproject.toml
  README.md
  LICENSE                     # MIT
  PLAN.md                     # this file
  NOTES.md                    # agent's decision log
  .env.example
  .gitignore                  # .env, .plainread/, plainread-out/, *.pdf, *.epub (except tests/fixtures)
  src/plainread/
    __init__.py
    cli.py                    # typer app: convert, clean, estimate
    config.py                 # env + flags -> Settings dataclass
    model.py                  # Book, Chapter, Block dataclasses + JSON (de)serialise
    llm.py                    # OpenAI client wrapper: retries, rate limit, token usage
    tokens.py                 # token estimate (chars/4 with a safety margin, swappable)
    readers/
      __init__.py             # detect format, dispatch
      epub.py                 # zip + OPF + spine + nav -> Book
      pdf.py                  # pdfplumber lines with positions -> Book
    cleanup/
      __init__.py             # run_cleanup(book, settings) -> (book, CleanupReport)
      normalize.py            # unicode, ligatures, hyphenation, line joins
      detect.py               # repeated lines, header/footer zones, page numbers
      patterns.py             # URL/domain regexes, promo phrases
      blocklist.txt           # built-in patterns (one per line, regex or plain)
      protect.py              # marks blocks that must never be removed
      judge.py                # optional LLM judge for unclear blocks
      report.py               # write cleanup_report.md + .json
    chunking.py               # Book -> list[Chunk], chapter and paragraph aware
    memory.py                 # StoryMemory, Glossary, overlap tail
    prompts/
      rewrite_system.txt
      rewrite_user.txt
      memory_update.txt
      judge.txt
      repair.txt
    rewrite.py                # main sequential loop
    checks.py                 # boundary and quality checks
    checkpoint.py             # per-chunk cache, state.json, invalidation
    estimate.py               # token/time/cost estimate
    writers/
      epub.py
      markdown.py
      html.py
      pdf.py                  # optional, see 10
  tests/
    fixtures/                 # public-domain only, see 13
    test_config.py
    test_readers.py
    test_cleanup.py
    test_chunking.py
    test_memory.py
    test_checks.py
    test_rewrite_mock.py
    test_checkpoint.py
    test_writers.py
    test_live.py              # skipped unless PLAINREAD_LIVE_TEST=1
```

### 5.1 The book model (`model.py`)

Every reader turns its input into this model, and every later stage only works on this model. That is what lets EPUB and PDF share one pipeline.

```python
@dataclass
class Block:
    id: str                 # stable, e.g. "c03-b0042"
    kind: str               # heading | paragraph | quote | epigraph | verse | list_item
                            # | caption | image | toc | title_page | copyright | separator
    text: str               # plain text (empty for image)
    html: str | None        # original inline markup (italics, bold) if any
    level: int | None       # heading level
    image_ref: str | None   # path inside the book assets for images
    source_loc: str         # "page 12" or "OEBPS/ch03.xhtml#p42", for reports
    protected: bool = False # never removed by cleanup
    rewrite: bool = True    # False = copied as-is (cover, toc, copyright, image)

@dataclass
class Chapter:
    id: str
    title: str
    blocks: list[Block]
    is_front_matter: bool = False
    is_back_matter: bool = False

@dataclass
class Book:
    title: str
    authors: list[str]
    language: str
    cover_image: str | None
    assets: dict[str, bytes]   # images, kept byte for byte
    chapters: list[Chapter]
    source_format: str         # "epub" | "pdf"
    source_sha256: str
```

Save the model as JSON in the checkpoint folder after reading and after cleanup, so later stages can restart without parsing the input again.

---

## 6. Reading and cleanup

### 6.1 EPUB reader

- Open the zip. Read `META-INF/container.xml`, then the OPF file.
- If `META-INF/encryption.xml` lists encrypted content files, stop with exit code 1 and the message "This EPUB is DRM protected. Plainread does not remove DRM."
- Get metadata (title, authors, language), the cover (`properties="cover-image"` or `<meta name="cover">`), the spine order and the nav (EPUB3 `nav.xhtml` or EPUB2 `toc.ncx`).
- Walk each spine XHTML file and map elements to blocks: `h1`-`h6` to heading, `p` to paragraph, `blockquote` to quote, `img`/`svg image` to image, `figcaption` to caption, `li` to list_item. Treat classes such as `epigraph` or `poem`/`verse`, and `p` runs with line breaks inside a stanza div, as epigraph and verse.
- Use the nav to find chapter boundaries and titles. If there is no usable nav, each spine file is a chapter.
- Mark the nav/TOC page, the cover page and the title page as `rewrite=False, protected=True`.

### 6.2 PDF reader

- If fewer than 20% of pages have a text layer, stop with exit code 1 and suggest `ocrmypdf input.pdf output.pdf`.
- For each page, take the lines with their y-position, font size and font name (pdfplumber `extract_words` grouped into lines).
- Find body font size as the most common size. Lines clearly bigger than body size, on their own, become heading candidates.
- Join lines into paragraphs: a new paragraph starts on a bigger vertical gap than usual, on indentation, or when the line before ends well short of the right margin and with `.`, `?`, `!`, `"` or `”`.
- Paragraphs carry on across page breaks. Do not split a paragraph just because the page ended. Join the last line of page N with the first body line of page N+1 when page N did not end the sentence.
- Chapters come from the PDF outline (bookmarks) if it exists. If not, they come from heading candidates that match `^(chapter|part|book)\b`, roman numerals, or a big font alone on a line near the top of a page.
- Extract images with `pypdf`. Skip tiny images (under 50x50 px, usually logos or decorations), but log them in the cleanup report.
- The first page is usually the cover. If page 1 is mostly one image or has very little text, render it as the cover image. If rendering is not possible without AGPL libs, use the biggest image on page 1 as the cover.
- Pages that look like a printed TOC (many lines ending in page numbers, or leader dots) become a `toc` block with `protected=True`. In the output, the TOC is rebuilt from real chapters, because the page numbers no longer mean anything. The original is kept in the report.

### 6.3 Cleanup: what to remove and what to keep

**Remove:**
- Watermarks and site stamps: `oceanofpdf.com`, `OceanofPDF.com`, `pdfdrive`, `z-lib`, `libgen`, `epub.pub`, `ebook3000`, `www.anything.com` printed on every page, and similar.
- Download-site promos: "Download more free ebooks at ...", "Visit ... for more books", "Get more free books at ...", "Join our Telegram channel ...".
- Running headers and footers: book title or chapter title repeated at the top of each page, author name, page numbers.
- Page numbers on their own: `12`, `- 12 -`, `Page 12`, `12 | Title`, roman numerals in front matter.
- Scanner and converter artifacts: lone garbage lines (`~~~`, `|||`, mostly non-letters), "Generated by ABC Amber...", converter credits, broken soft hyphens, zero-width chars.
- Promo sections injected into EPUBs: a short spine file that only has links to a download site, often first or last.

**Keep (protected, never removed by rules or by the judge):**
- Cover image and cover page.
- Title page, half title, dedication, epigraphs.
- Table of contents (rebuilt for output, see 6.2).
- Copyright and legal pages. These are copied as-is, not rewritten. Only a single line that matches a blocklist promo pattern can be removed from them.
- All chapter headings, part headings and section breaks (`* * *`, `#`).
- Images, figures, maps, captions.
- Footnotes and endnotes (rewritten like normal text, and linked to their place where possible).
- The author's own foreword, preface, afterword, acknowledgements, "About the author".

**The rule when unsure: keep it.** A bit of junk left in costs the reader very little. A missing paragraph costs much more.

### 6.4 Normalisation (always on, logged but not "removals")

- Unicode NFC. Replace ligatures (`ﬁ` to `fi`, `ﬂ` to `fl`) and remove soft hyphens and zero-width chars.
- **Hyphenation repair:** when a line ends in `word-` and the next line starts with lowercase letters, join them. To choose between `exam-ple` to `example` and a real hyphen (`well-known`), count both forms across the whole book. Use the joined form if it appears elsewhere, or if neither appears. Keep the hyphen if the hyphenated form appears elsewhere.
- Fix line wraps inside paragraphs (PDF), and collapse repeated spaces.
- Keep smart quotes and dashes from the source. Do not change the author's punctuation style here.

### 6.5 Detection approach

Each candidate line or block gets a **score from 0 to 1** and a list of **reasons**. Signals:

1. **Repeated-line frequency (PDF):** normalise each line in the top and bottom 10% of a page (lowercase, digits to `#`, trim whitespace). If a normalised line appears on more than 30% of pages (configurable), it is a header or footer: score 0.9. If it appears on 10-30%, score 0.6. If a line also appears in the middle of the page on many pages, it is probably a watermark. Use the same check there.
2. **Repeated-block frequency (EPUB):** the same short paragraph (under 200 chars) appearing in 3 or more spine files: score 0.7, raise to 0.95 if it also has a URL or blocklist hit.
3. **Page number patterns:** a line in the header/footer zone that matches page number regexes and lines up with the real page index (within a fixed offset): score 0.95.
4. **URL and domain patterns:** a line that is mostly a URL or domain: score 0.8. A URL inside a normal sentence (for example the author mentions a website): score 0.2, so it is kept.
5. **Blocklist:** `cleanup/blocklist.txt` holds built-in patterns, and `--blocklist FILE` adds more. Each line is a plain string (case-insensitive) or `re:<regex>`. A hit: score 0.95.
6. **Promo phrase patterns:** "download", "free ebooks", "visit", "telegram", "whatsapp group" next to a domain: score 0.85.
7. **Garbage ratio:** fewer than 40% letters in a line over 3 chars: score 0.7.

Decisions:
- Score `>= 0.8`: remove (unless protected).
- Score `0.5` to `0.8`: **ambiguous**. Keep it by default. With `--llm-judge`, ask the model (prompt in 8.5). It must return `REMOVE` or `KEEP` with a reason. Remove only when it says `REMOVE`.
- Score `< 0.5`: keep.
- A watermark inside a real paragraph (for example `...said Tom. OceanofPDF.com He turned...`) removes **only the matched span**, not the paragraph.

### 6.6 Cleanup report and dry run

The cleanup step always writes `cleanup_report.md` and `cleanup_report.json` in the output folder.

```markdown
# Cleanup report: The Example Book

Removed 412 items, kept 3 ambiguous items, 0 judged by LLM.

| # | Location | Rule | Score | Text |
|---|----------|------|-------|------|
| 1 | page 4 (footer) | page_number | 0.95 | `4` |
| 2 | page 4 (header) | repeated_line (88% of pages) | 0.90 | `THE EXAMPLE BOOK` |
| 3 | page 7 (inline) | blocklist: oceanofpdf.com | 0.95 | `OceanofPDF.com` |

## Kept but suspicious (please check)
| page 33 | url_in_line | 0.60 | `www.example.org/maps` |

## Protected blocks
cover, title page, toc (pages 3-4), copyright (page 2)

## Normalisation
hyphen joins: 231, ligatures fixed: 88
```

In the report, group the same rule and text together ("`OceanofPDF.com` x 312, pages 1-312"), so the report stays short.

`--dry-run` (on `convert` or `clean`) runs reading, cleanup, chunking and estimate, writes the report and `chunks_preview.md` (the first 3 chunks with their boundaries marked), and makes **no** model calls, except the judge when `--llm-judge` is also set.

---

## 7. Chunking and continuity

This is the most important part of the design. The book is rewritten in pieces, but the reader must feel it is one book.

### 7.1 Chunking rules (`chunking.py`)

- Chunks never cross a chapter boundary. A new chapter always starts a new chunk.
- Chunks are made of whole blocks. A paragraph is never split, except when one paragraph is bigger than `--max-chunk-tokens`. Then it is split at sentence boundaries only, and never inside quotes if it can be avoided.
- Sentence splitting: use a simple rule-based splitter that knows common abbreviations (`Mr.`, `Mrs.`, `Dr.`, `St.`, `e.g.`, `i.e.`, initials such as `J. R.`). It must be unit tested.
- Target chunk size: fill blocks until adding the next one would pass `--max-chunk-tokens` (default 1500 source tokens). Small last chunks (under 25% of the max) are merged into the chunk before them in the same chapter.
- Blocks with `rewrite=False` (image, toc, copyright, cover, separator) are passed through and never sent to the model, but they stay in their place in the chapter.
- Headings go with the chunk that follows them, so the model sees "Chapter 3: The Storm" together with its first paragraphs.
- Each chunk keeps the list of block IDs it holds.

Why 1500 tokens: it is big enough for the model to see a full scene, and small enough that a 31B model does not start to drop or merge paragraphs. The output also has to fit in the context window with the memory and prompt. Allow the user to change it.

### 7.2 Context budget per call

For each rewrite call, build the prompt from these parts, in this order of priority:

| Part | Budget (approx tokens) | Notes |
|---|---|---|
| System prompt | 600 | Fixed |
| Glossary (relevant entries) | up to 400 | See 7.4 |
| Story so far | up to 400 | See 7.3 |
| Overlap tail | up to 150 | Last 3 rewritten sentences, marked do not rewrite |
| Source chunk | up to `--max-chunk-tokens` | |
| Room for output | about 1.5x the chunk | Simple English and translations are often longer |

If the total would go over `PLAINREAD_CONTEXT_TOKENS`, cut glossary entries first, then shorten the story so far, and finally use a smaller chunk size. Never cut the source chunk itself.

Token counts come from `tokens.py`. Use `ceil(len(text) / 3.5)` with a 10% margin as the default estimate, and keep it behind one function so a real tokenizer can be added later. Use the `usage` field from API responses to log real numbers.

### 7.3 Story so far (rolling memory)

- A short plain summary of **what has already happened in chunks that are already done**, kept under about 250 words.
- It is updated after each chunk by the memory update call (8.3), using only the previous memory and the current chunk. It never sees later text.
- It also holds a one-line "where we are now": current chapter, place, who is present, point of view and tense.
- It is **context only**. The prompt tells the model it must never copy it, recap it or mention it in the output.
- When a new chapter starts, compress older chapter events into one or two lines each, so the memory stays inside the budget.

### 7.4 Glossary and consistency table

A JSON table that grows as the book goes on:

```json
{
  "terms": [
    {
      "source": "Ebenezer Scrooge",
      "type": "character",
      "render": "Ebenezer Scrooge",
      "aliases": ["Scrooge", "Mr. Scrooge"],
      "note": "Old businessman, very mean with money",
      "first_seen_chunk": 1
    },
    {
      "source": "counting-house",
      "type": "term",
      "render": "office",
      "note": "Use 'office' every time",
      "first_seen_chunk": 1
    }
  ]
}
```

- **Names are never changed.** `render` for a character or place is the same as `source` in English mode. In translation mode, it is the chosen spelling or transliteration in the target language, chosen once and then fixed.
- For hard words and invented terms, `render` is the simple word chosen the first time. The same word is used every time after that.
- `note` only holds what the reader knows **so far**. Notes must not describe things revealed later. They are updated as the story goes on.
- Relevant entries for a chunk: every entry whose `source` or `aliases` appear in the chunk, plus up to 10 entries seen most recently. Sort by relevance and cut to the budget.
- There is **no forward pre-pass** over the whole book to collect names or summaries. That would leak later events into early prompts. The glossary only knows what has already been read.

### 7.5 Overlap tail

- The last 2-3 sentences of the **previous chunk's rewritten output** (not the source) go into the prompt between `<previous_text>` tags, with a clear "Do not rewrite or repeat this" instruction.
- This gives the model the voice, tense and the exact last moment, so the new chunk flows on from it.
- The source chunks themselves never overlap. Every source block is in exactly one chunk. Then the boundary can't be rewritten twice.

### 7.6 No spoilers rule

- Only backward context is ever passed in: story so far, glossary and overlap tail, all built from text already processed.
- The prompt forbids adding events, hints or descriptions that are not in the current source chunk.
- The prompt also forbids explaining what something "will" mean later, or telling the reader things the characters do not know yet.
- The checks (section 9) flag new named entities that appear in the output but not in the source chunk, the glossary or the memory.

### 7.7 Paragraph ID mapping

Every source block in a chunk is sent with an ID tag, and the model must return the same tags, in the same order, one rewritten block per tag:

```
[[c03-b0042]]
It was a dark and stormy night; the rain fell in torrents...
[[c03-b0043]]
"You must go," she said, with an air of considerable agitation.
```

The model answers:

```
[[c03-b0042]]
It was a dark night with a big storm. Heavy rain was falling...
[[c03-b0043]]
"You must go," she said. She looked very worried.
```

This keeps structure exact, lets each rewritten block go back to its place in the output book, and makes "something is missing" a simple check.

---

## 8. Prompts

Store prompts as text files in `src/plainread/prompts/`, with `{placeholders}` filled by `str.format`-style code (escape literal braces). Each file starts with a `# version: N` line. The prompt version is part of the cache key (section 11), so changing a prompt only redoes chunks from then on when the user asks.

### 8.1 `rewrite_system.txt`

```
You rewrite books into simple, easy {language_name} for readers at CEFR level {level}.

Your job:
- Rewrite ONLY the text inside <source>. Keep every event, fact, character, place, number and line of dialogue.
- Use common, everyday words. {level_rules}
- Use short sentences. One idea per sentence when you can.
- Keep the same order of events. Do not add, remove, or move anything.
- Keep dialogue as dialogue, in quotation marks, spoken by the same person.
- Keep the point of view and tense of the original.
- Keep names exactly as given in the glossary. Use the glossary word for any term listed there, every time.
- Keep the feeling of the scene (funny, sad, scary) using simple words.

Never:
- Never repeat or rewrite the text inside <previous_text>. It is already done.
- Never summarise, recap, or say what happened before ("As we saw...", "Earlier...").
- Never add events, hints, explanations or information that is not in <source>.
- Never tell the reader what will happen later.
- Never add notes, titles, comments or introductions of your own.
- Never use the words from <story_so_far> unless they are also in <source>.

Format:
- The source has blocks that start with a tag like [[c01-b0001]].
- Return every tag, in the same order, each followed by the rewritten block.
- Return nothing else. No preface, no closing line.
```

`level_rules` by level (keep these in `config.py`, easy to edit):

- **A2:** "Use mostly the 1,500 most common English words. Sentences of 8-12 words. Explain any needed hard word with a few easy words the first time. Avoid idioms, phrasal verbs that are hard to guess, and the passive voice."
- **B1:** "Use mostly the 3,000 most common English words. Sentences of 10-16 words. Replace idioms and old-fashioned phrases with plain ones. Use the passive voice only when needed."
- **B2:** "Use common words but keep some richer vocabulary when the meaning is clear from context. Sentences up to about 20 words. Keep some of the author's style."

In translation mode, `language_name` becomes the target language (for example "Hindi") and the system prompt adds: "Write in natural, simple {language_name} that a reader at this level can understand. Keep names in the spelling given in the glossary. Do not leave English sentences untranslated, except names and terms the glossary keeps in English."

### 8.2 `rewrite_user.txt`

```
<book>{title} by {authors}</book>
<position>Chapter {chapter_index} of {chapter_count}: "{chapter_title}". Part {chunk_in_chapter} of this chapter.</position>

<glossary>
{glossary_lines}
</glossary>

<story_so_far>
Context only. Do not repeat, recap or mention this.
{story_so_far}
</story_so_far>

<previous_text>
Already written. Do not rewrite or repeat. Continue straight after it.
{overlap_tail}
</previous_text>

<source>
{tagged_blocks}
</source>
```

For the first chunk of the book, `story_so_far` is "This is the start of the book." and `previous_text` is "(none)".

`glossary_lines` format: `- Scrooge (character): keep as "Scrooge". Old businessman, very mean with money.`

### 8.3 `memory_update.txt`

Run after each chunk is accepted. Use `PLAINREAD_JUDGE_MODEL`. Ask for JSON. If the server supports `response_format={"type":"json_object"}`, use it. If not, extract the first JSON object from the reply and validate it.

```
You keep reading notes for a book, so that the next part can be rewritten consistently.

You get the current notes and the part that was just read. Update the notes.

Rules:
- Use ONLY the current notes and the part just read. Do not guess what happens next.
- story_so_far: a short summary of everything read so far, under 250 words. Put most detail on the latest events. Shrink older events to one line each.
- now: one line with the current chapter, place, characters present, point of view and tense.
- new_terms: names of people, places, things, and hard words that appeared in this part and are not in the glossary yet. For people and places, render is the name exactly as written{render_rule}. For hard words, render is the simple word that was used in the rewrite.
- updated_notes: short notes for existing glossary entries, only if this part revealed something new about them. Only write what the reader knows now.

Return only JSON in this shape:
{"story_so_far": "...", "now": "...", "new_terms": [{"source": "...", "type": "character|place|thing|term", "render": "...", "aliases": [], "note": "..."}], "updated_notes": [{"source": "...", "note": "..."}]}

<current_notes>
{story_so_far}
{now}
</current_notes>

<glossary>
{glossary_lines}
</glossary>

<part_original>
{source_text}
</part_original>

<part_rewritten>
{rewritten_text}
</part_rewritten>
```

`render_rule` in translation mode: ", written in {language_name} script if that is normal for names in {language_name}. Choose one spelling and keep it."

Merge rules in code: never overwrite an existing `render` value (that keeps names fixed), add aliases, cap notes at 30 words, drop terms with empty `source`.

### 8.4 Verse, epigraphs and quotes

Poems, songs and epigraphs lose a lot when rewritten. With `--verse both` (default), keep the original lines and add a simple meaning right after them, styled as a note ("In simple words: ..."). `keep` copies verse as-is. `rewrite` treats it like prose. Use a small separate prompt variant, or add a line to the system prompt for verse blocks: "For blocks marked VERSE, return the original lines unchanged, then a line starting with 'In simple words:' and a short plain meaning."

### 8.5 `judge.txt` (cleanup)

```
You help clean a book file. Some lines may be junk that was added to the book
(website watermarks, download ads, page headers, page numbers). Others are real
parts of the book and must stay.

Look at the CANDIDATE line in its context. Answer with one word, REMOVE or KEEP,
then a short reason on the same line. If you are not sure, answer KEEP.

Context before:
{before}

CANDIDATE:
{candidate}

Context after:
{after}

Why it was flagged: {reasons}
```

Parse the first word. Anything other than a clear `REMOVE` means keep.

### 8.6 `repair.txt` (one retry after a failed check)

Sent as a follow-up turn with the original messages: "Your answer had a problem: {problem}. Rewrite the same <source> again, following all rules. Return every tag [[...]] in order: {expected_ids}." Allow only **one** repair try per chunk, then mark the chunk `needs_review` and move on (see 9).

---

## 9. Checks after each chunk (`checks.py`)

Run these after every rewrite, before the chunk is accepted and before the memory update.

| Check | Rule | On failure |
|---|---|---|
| Tags present | Every expected `[[id]]` appears once, in order, and no unknown ids | repair |
| Not empty | Every block has some text | repair |
| Length ratio | Output/source chars per chunk between 0.6 and 1.6 (English), 0.4 and 2.5 (translation). Per block between 0.3 and 2.5. Make these configurable | repair |
| Overlap repeat | First 2 sentences of output are not near-copies of the overlap tail (normalised similarity over 0.8 with `difflib.SequenceMatcher`) | strip the repeated sentences. If more than 2, repair |
| Internal dedupe | No sentence of 8+ words appears twice in the chunk, unless it is twice in the source | repair |
| Cross-chunk dedupe | No sentence of 10+ words in output matches one in the last 3 accepted chunks, unless the source repeats it | strip and log |
| Recap phrases | Flag "as we saw", "as mentioned", "earlier in the story", "previously", "in the last chapter", "to recap", "in summary" when they are not in the source | repair |
| Meta text | Reject "Here is the rewritten", "Sure,", "I have simplified", "Note:" at the start, and `<think>` blocks (strip those first, they are allowed but must be removed) | strip, or repair if it remains |
| Names kept | Every capitalised name from the glossary that appears in the source block appears in the output block (or its `render`) | repair |
| Numbers kept | Numbers and years in the source appear in the output (digits, or words in translation mode) | log warning only |
| New entities | Capitalised words in output that are not in the source chunk, glossary or a common-words list | log warning, flag for review if more than 3 |
| Language | In translation mode, a rough script/stopword check that the output is in the target language | repair |
| Level (optional) | With `[metrics]` installed, record rare-word rate and readability per chunk in the run report | report only |

A chunk that still fails after one repair is accepted **with the best answer** and marked `needs_review` (if tags are missing, the missing blocks keep their original text and are marked in the output with a small "[not simplified]" marker that the user can search for). The run carries on. At the end, `run_report.md` lists all `needs_review` chunks with their reasons, and the exit code is `4`.

---

## 10. Output

Output folder layout:

```
plainread-out/the-example-book/
  The Example Book (Plainread B1).epub
  The Example Book (Plainread B1).md
  The Example Book (Plainread B1).html     # if requested
  cleanup_report.md
  cleanup_report.json
  run_report.md                            # stats, timings, tokens, needs_review list
```

### 10.1 Why EPUB first

- EPUB is reflowable, so it reads well on phones, tablets and e-readers at any font size. That matters most for people reading in a second language, who often want bigger text.
- It keeps the structure we cared about in cleanup: the cover, a real clickable table of contents, chapters, images.
- It opens in Apple Books, Google Play Books, KOReader and Calibre, and Kindle via Send to Kindle, which accepts EPUB.
- **Markdown** is written too, because it is easy to read in any editor, easy to diff against the original, and handy for checking quality.
- **HTML** (one self-contained file with images inlined as base64) is for reading in a browser without any app.
- **PDF output is optional and off by default.** Fixed pages are worse for reading on small screens, and good PDF output needs heavy dependencies. If `--format pdf` is asked for, try `pandoc` or `weasyprint` if found on the system. Otherwise print a clear message and skip it. Never make it a core dependency.

### 10.2 EPUB writer

- EPUB 3 with a `nav.xhtml`, plus a `toc.ncx` for older readers.
- One XHTML file per chapter. Keep the original cover image as the cover. Copy images byte for byte.
- Title in metadata: `"<Original title> (Plainread <level>[, <language>])"`. Authors stay the original authors. Set `dc:language` to the output language.
- Add a short front page after the title page: "This is a simplified version of <title> by <author>, rewritten in easy English at level <level> by Plainread using the <model> model. It is not the original text. Some of the author's style is lost." In translation mode, write this in the target language and also in English.
- Rebuild the TOC from chapter titles (rewritten titles, with the original title in a smaller line under each heading).
- Keep italics and bold where the model kept the words. Do not try too hard: if the inline markup can't be mapped, plain text is fine.
- Validate the EPUB in tests: mimetype first and uncompressed, OPF parses, every manifest item exists, every spine item is in the manifest. If `epubcheck` is installed, run it in an optional test.

---

## 11. Checkpoints and resume (`checkpoint.py`)

Checkpoint folder: `.plainread/<source_sha256[:16]>-<settings_hash[:8]>/` next to the output folder (configurable with `--work-dir`).

```
.plainread/3fa9c1...-a1b2c3d4/
  state.json            # settings (no secrets), progress, chunk count, totals
  book.raw.json         # after reading
  book.clean.json       # after cleanup
  chunks.json           # chunk plan: ids and block ids
  chunks/
    0001.json           # one file per accepted chunk
    0002.json
```

Each `chunks/NNNN.json`:

```json
{
  "chunk_index": 1,
  "cache_key": "sha256(model|level|lang|prompt_versions|source_text_hash|prev_chunk_cache_key)",
  "block_ids": ["c01-b0001", "c01-b0002"],
  "output": {"c01-b0001": "...", "c01-b0002": "..."},
  "memory_after": {"story_so_far": "...", "now": "...", "glossary": {...}},
  "checks": {"passed": true, "warnings": [], "needs_review": false},
  "usage": {"prompt_tokens": 2100, "completion_tokens": 1650, "seconds": 41.2},
  "attempts": 1
}
```

- Write each file atomically (write to `.tmp`, then `os.replace`).
- A chunk is "done" only after its rewrite passed checks (or was marked needs_review) **and** its memory update succeeded. Then both are saved in one file.
- The cache key includes the previous chunk's key, so a change early in the book invalidates everything after it. That is correct, because memory flows forward.
- `--resume`: load `state.json`, check the source hash, find the last chunk in an unbroken run of valid files, load its `memory_after`, and carry on from the next chunk.
- If settings changed (model, level, lang, prompt version), the settings hash changes, so a new folder is used. Tell the user: "Settings differ from the saved run, starting fresh. Use the same flags to resume the old run."
- Without `--resume` or `--restart`, if a checkpoint exists, ask the user what to do (or stop with a message when the terminal is not interactive).
- `Ctrl+C`: finish writing the current state, print "Stopped. Run again with --resume to continue.", exit 130.

---

## 12. LLM client, retries, rate limits, estimate

### 12.1 `llm.py`

- One `LLMClient` class wrapping `openai.OpenAI(base_url=..., api_key=..., timeout=...)`, with `chat(messages, model, temperature, max_tokens, json_mode=False) -> (text, usage)`.
- Strip `<think>...</think>` blocks and leading or trailing whitespace from replies.
- Set `max_tokens` from the budget in 7.2.
- **Retries:** on timeouts, connection errors, HTTP 429 and 5xx, retry up to 5 times with exponential backoff and jitter (2s, 4s, 8s, 16s, 32s, plus up to 1s random). Respect a `Retry-After` header when present.
- **No retry** on 400, 401, 403, 404. Print a clear message: "The API rejected the request (401). Check PLAINREAD_API_KEY." or "Model 'x' not found. Check PLAINREAD_MODEL."
- **Context too long** errors (400 with words like "context length" or "maximum context"): split the chunk in half at a block boundary and try both halves in order. Log it.
- **Rate limit:** a simple token bucket using `PLAINREAD_RPM`.
- **Startup check:** before the first long run, send one tiny request ("Reply with OK") to check URL, key and model. Fail fast with a helpful message.
- Every call is logged at debug level with chunk index, tokens and time. Never log the key or full prompts at info level.

### 12.2 Estimate (`estimate.py`)

Printed before every `convert` run, and by `plainread estimate`:

```
Book:            The Example Book (312 pages, PDF)
After cleanup:   86,400 words, 41 chapters
Chunks:          84 (max 1,500 tokens each)
Model calls:     ~168 rewrite + memory, +~8 repairs expected
Tokens (est.):   ~420k input, ~210k output
Time (est.):     ~2h 20m at 25 output tokens/sec
Cost (est.):     $0.00 (set PLAINREAD_PRICE_IN / PLAINREAD_PRICE_OUT for paid APIs)
Start? [y/N]
```

- Input tokens per chunk = system + glossary budget + memory budget + overlap + chunk. Output = 1.3 x chunk. Memory call = chunk + output + 600.
- Speed: use `--tokens-per-sec` (default 25), and after the first 3 real chunks, print a better estimate from measured speed.
- Show a `rich` progress bar during the run: chunk N of M, chapter name, elapsed, remaining.

---

## 13. Testing plan

### 13.1 Fixtures (public domain only)

- `tests/fixtures/christmas_carol.epub`: "A Christmas Carol" by Charles Dickens, from Project Gutenberg (ebook #46). Short, 5 staves, public domain, has named characters and old-fashioned words, which makes it a good test. Keep the Gutenberg licence text in it, as their terms ask. Plainread treats the Gutenberg licence header and footer as `copyright` blocks, so they are copied as-is and not rewritten.
- `tests/fixtures/make_fixtures.py`: generates synthetic PDFs with `reportlab` from a small public-domain text (for example the first stave of the same book):
  - `junk.pdf`: running header "A CHRISTMAS CAROL", footer page numbers, `OceanofPDF.com` stamped on each page bottom, one inline watermark inside a paragraph, a "Download more free books at www.example-ebooks.com" page, hyphenated line breaks, a cover image page, a TOC page with leader dots, and a URL inside a real sentence (must be kept).
  - `scanned.pdf`: image-only pages (must give exit code 1).
- `tests/fixtures/junk.epub`: built in code from small XHTML strings: an injected promo spine file, a repeated promo paragraph in 3 chapters, a real epigraph, a cover, and a nav.
- Never add copyrighted books to the repo. Add a test that fails if any file in `tests/fixtures/` is over 2 MB, as a guard.

### 13.2 Unit tests

- **config:** env loading, flags override env, missing `PLAINREAD_BASE_URL` gives exit 2, key never shows in `repr(settings)`.
- **readers:** EPUB gives the right chapter count, titles, cover and nav. PDF joins lines into paragraphs, carries paragraphs across pages and finds chapters. DRM EPUB and scanned PDF are rejected.
- **cleanup:**
  - On `junk.pdf`: every page number, header, footer and `OceanofPDF.com` is removed. The inline watermark is removed but the paragraph stays. The promo page is removed. The cover, TOC and real URL sentence are kept.
  - On `junk.epub`: the promo file and repeated promo are removed. The epigraph and nav are kept.
  - Hyphenation: `exam-\nple` becomes `example` and `well-\nknown` stays `well-known` when `well-known` appears elsewhere.
  - Protected blocks are never removed, even with a blocklist hit (except the inline span rule).
  - `--keep-all` removes nothing.
  - The report groups repeats and lists ambiguous items.
- **chunking:** no chunk crosses a chapter, no paragraph split below the limit, an oversized paragraph splits only at sentence ends, abbreviations (`Mr. Scrooge`) do not end sentences, every block id appears in exactly one chunk, small tails merge, `rewrite=False` blocks are never in a model chunk.
- **memory:** glossary merge never changes an existing `render`, relevant-entry selection picks entries present in the chunk, budget trimming order is right.
- **checks:** each check in section 9 has a pass case and a fail case, including overlap repeat stripping and `<think>` stripping.
- **checkpoint:** atomic writes, resume picks up from the right chunk with the right memory, settings change makes a new folder, a corrupt last file is redone.
- **writers:** EPUB structure is valid (see 10.2), the TOC matches chapters, the cover and images exist, Markdown has headings in order.

### 13.3 Pipeline tests with a fake model

`FakeLLM` implements the same interface as `LLMClient`:
- The rewrite reply echoes each tagged block, upper-cased or with a marker, so the output can be checked.
- The memory reply returns valid JSON with a growing summary.
- Modes to trigger failures: drop a tag, repeat the overlap tail, add a recap phrase, return 429 twice, raise context-too-long.

Tests:
- A full `convert` on `christmas_carol.epub` with `FakeLLM` produces an EPUB with all chapters and all blocks in order.
- **No-spoiler test:** record every prompt sent. For chunk N, assert that no text that is unique to chunks after N appears in the prompt. Use sentences from later chunks as needles.
- **Boundary test:** the overlap tail in prompt N equals the last sentences of output N-1, and output N never starts with them after checks.
- Resume test: kill after chunk 3 (raise in the fake), rerun with `--resume`, assert chunks 1-3 are not called again and the final output equals a clean single run.
- Repair flow: a dropped tag gets one repair and then passes. Two failures give `needs_review` and exit code 4.

### 13.4 Golden checks

- Snapshot `cleanup_report.json` and `chunks.json` for each fixture into `tests/golden/`. Compare in tests. Update with `pytest --update-golden` only when the change is intended.

### 13.5 Live test (opt-in)

`tests/test_live.py`, skipped unless `PLAINREAD_LIVE_TEST=1` and env vars are set. Runs `--sample 2` on stave 1 of "A Christmas Carol" with the real model and checks:
- All tags returned, no `needs_review`.
- "Scrooge" and "Marley" appear in the output.
- Average sentence length goes down compared with the source.
- With `[metrics]`, the Flesch reading ease score goes up.
- No recap phrases, and the first sentence is not a copy of anything in the prompt's `previous_text`.

---

## 14. Error handling summary

| Situation | Behaviour |
|---|---|
| File missing, wrong extension | Exit 1, clear message |
| DRM EPUB | Exit 1, "DRM protected, Plainread does not remove DRM" |
| Scanned PDF, no text layer | Exit 1, suggest `ocrmypdf` |
| Broken EPUB (bad zip, missing OPF) | Exit 1, show which file failed |
| PDF with no outline and no detected chapters | Warn, treat each ~10 pages as a "Part" so chunking still works |
| Missing env vars | Exit 2, name the missing var, point to `.env.example` |
| API unreachable / auth error / model missing at startup | Exit 2 or 3, specific message |
| API fails mid-run after retries | Save checkpoint, exit 3, "run again with --resume" |
| Bad JSON from memory update | Retry once with "Return only valid JSON". If it fails again, keep the previous memory, add the new names found by a simple capitalised-word scan, log a warning |
| Chunk fails checks twice | Accept best answer, mark `needs_review`, carry on, exit 4 at the end |
| Disk write error | Exit 1, the checkpoint stays valid because writes are atomic |
| Ctrl+C | Save, exit 130 |

---

## 15. Translation mode

- `--lang CODE` turns it on. Keep a small map of codes to language names in `config.py` (at least `hi`, `ur`, `bn`, `vi`, `th`, `id`, `es`, `fr`, `de`, `pt`, `ar`, `zh`, `ja`, `ko`). An unknown code is still allowed, with a warning, and the code itself is used in the prompt.
- The same pipeline runs: cleanup, chunking, memory, glossary, checks. Only the prompts and some check thresholds change.
- Names get a fixed spelling in the target language through the glossary (`render`), chosen the first time and never changed.
- At the start of every translation run, print:
  "Translation quality depends a lot on the model. Some models handle some languages poorly. Try `--sample 3` first and read the result before running the whole book."
- No hard list of "supported" languages, because that depends on the model the user brings.

---

## 16. Build order (one weekend)

Each milestone ends with tests passing and a commit. Do not start the next one until the current one is done. Keep commits small, with plain messages.

### Saturday

**M0. Skeleton (about 1 hour)**
- `pyproject.toml`, `src/` layout, `typer` app with three subcommands that print "not yet", `config.py`, `.env.example`, `.gitignore`, `LICENSE` (MIT), ruff and pytest set up.
- Done when: `plainread --help` works, `pytest` runs, config tests pass, `.env` is ignored.

**M1. Book model and readers (about 3 hours)**
- `model.py`, EPUB reader, PDF reader, fixture generator script, Gutenberg EPUB fixture.
- Done when: reader tests pass, and `plainread clean book.epub --dry-run --keep-all` prints chapter titles and block counts.

**M2. Cleanup and report (about 3 hours)**
- Normalise, detect, patterns, blocklist, protect, report, `--dry-run`. The judge can be a stub that returns KEEP.
- Done when: all cleanup tests pass on `junk.pdf` and `junk.epub`, and the report looks like 6.6.

**M3. Chunking and estimate (about 1.5 hours)**
- `chunking.py`, `tokens.py`, `estimate.py`, `chunks_preview.md`.
- Done when: chunking tests pass and `plainread estimate` prints the block in 12.2.

### Sunday

**M4. LLM client and rewrite loop (about 4 hours)**
- `llm.py` with retries and rate limit, prompts, `memory.py`, `checks.py`, `rewrite.py`, `checkpoint.py`, `FakeLLM`.
- Done when: fake-model pipeline tests pass, including no-spoiler, boundary, resume and repair tests.

**M5. Writers (about 2 hours)**
- EPUB, Markdown, HTML writers. Optional PDF via pandoc or weasyprint if present.
- Done when: writer tests pass and the fake-model EPUB opens in a reader (check by hand once in Calibre or Apple Books).

**M6. Real model, translation, polish (about 2 hours)**
- Run `--sample 3` on the Gutenberg fixture against the real `gemma4:31b` endpoint. Tune prompt wording and check thresholds from what you see. Write down changes in `NOTES.md`.
- Translation flag and warning. `--llm-judge` for real. Run report. Real-model judge.
- README, screenshots of before and after text.
- Done when: all acceptance criteria in section 17 pass.

**Stretch (only if time is left):** `[metrics]` extra and level report, `epubcheck` test, a `--glossary FILE` flag to give names upfront, a side-by-side HTML view (original and simple text next to each other).

---

## 17. Acceptance criteria

The build is done when all of these are true:

1. `pip install .` then `plainread convert tests/fixtures/christmas_carol.epub -o out/ --level B1 --yes` produces a valid EPUB and a Markdown file using the real model from env vars, with nothing hard-coded.
2. Changing only `PLAINREAD_MODEL` and `PLAINREAD_BASE_URL` makes it work with a different OpenAI-compatible server and model.
3. The output EPUB has the original cover, a working TOC, all chapters in order, and the Plainread notice page.
4. On `junk.pdf`, the cleanup report lists every injected watermark, promo, header, footer and page number, and the output has none of them. The cover, TOC, real URL sentence and every real paragraph are still there.
5. `--dry-run` writes the cleanup report and estimate and makes zero rewrite calls.
6. Every source block appears exactly once in the output, in the original order (checked by the block-id test).
7. The no-spoiler test passes: no prompt for chunk N contains text from a later chunk.
8. No chunk output starts with a repeat of the previous chunk's last sentences, and no recap phrases that are not in the source.
9. Names in the glossary are spelled the same everywhere in the output.
10. Killing the run partway and rerunning with `--resume` does not redo finished chunks, and the final output matches an uninterrupted run (with the fake model).
11. `--lang hi --sample 2` produces Hindi output and prints the quality warning.
12. `grep -r` for the API key value across the output and checkpoint folders finds nothing. The repo has only `.env.example`.
13. `pytest` and `ruff check` pass. The live test passes when it is turned on.
14. The README covers everything in section 18.

---

## 18. README outline

1. **Plainread**: one line. "Turn any book you own into easy English (or another language), chapter by chapter, without losing the story."
2. **Who it's for**: English learners, second-language readers, anyone who gives up on books because of hard words.
3. **What it does**: before and after sample (2 short paragraphs from a public-domain book), the pipeline in 5 bullets.
4. **What it keeps and what it cleans**: cover, TOC, chapters, images stay. Ads, watermarks, headers and page numbers go. Link to the dry-run report.
5. **Install**: Python 3.11+, `pip install .` (later `pipx install plainread`).
6. **Set up a model**: `.env` from `.env.example`. Examples for Ollama (`gemma4:31b`), a hosted OpenAI-compatible API, and LM Studio. Note on model size and speed.
7. **Usage**: the commands from section 4, with `--sample` first as the suggested way to try.
8. **Reading levels**: what A2, B1 and B2 mean, in plain words.
9. **Translation**: how to use `--lang`, and the quality warning.
10. **Resume, time and cost**: checkpoints, `--resume`, the estimate.
11. **How continuity works**: short version of section 7 (story so far, glossary, overlap, no spoilers).
12. **Limits**: no OCR, no DRM removal, style is simplified, always a "not the original" notice.
13. **Copyright**: see section 19.
14. **Development**: tests, fixtures, fake model, live test flag.
15. **License**: MIT.

---

## 19. Licence and copyright

- The code is under the **MIT licence** (`LICENSE` file, copyright holder "Nadeem Sajjad").
- The repo ships **no copyrighted text**. Test fixtures are public domain (Project Gutenberg) or generated from public-domain text.
- The README states clearly:
  - "Use Plainread only on books you own or have the right to adapt, or on public-domain books. A simplified version is a derivative work. Keep it for your own personal reading, and do not share or sell it unless the book is public domain or you have permission."
  - "Plainread does not remove DRM and will refuse DRM-protected files."
  - "Watermark cleanup is for junk added by download sites to files you already have the right to read. It is not a way to strip a publisher's or author's rights notice." This is also why copyright pages are protected and copied as-is.
- Every output book carries the "simplified by Plainread, not the original text" notice page.

---

## 20. Notes for the coding agent

- Keep functions small and typed. Use dataclasses, not dicts, inside the code. Use JSON only at the edges (checkpoints, reports, model replies).
- Every stage takes a `Book` (or chunks) and returns a new one. Do not keep hidden global state. This makes resume and testing simple.
- Never put real secrets, private URLs or host names in code, tests, docs or commit messages. Examples use `http://localhost:11434/v1` and `changeme`.
- Prefer keeping text over removing it, in every unclear case.
- If the model keeps breaking a rule, fix it in the prompt or the checks, not by quietly lowering thresholds. Log what you tried in `NOTES.md`.
- Do not add features outside this plan before the acceptance criteria pass.
