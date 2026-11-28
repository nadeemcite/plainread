# Design notes

Where the build differs from [PLAN.md](PLAN.md), and why. Plainread was built with an AI coding assistant working from PLAN.md; these notes are its decision log.

## Reading

- **EPUB chapters come from top-level nav anchors, not one per spine file.** The Gutenberg fixture puts the whole book in one XHTML file, so splitting by file would give one chapter. Chapters with no body text (title-only nav entries such as "IN PROSE") merge into the next chapter.
- **Gutenberg boilerplate** is detected by the `pg-boilerplate` class and `pg-header` / `pg-footer` ids, plus any spine file whose title or first heading says copyright or licence. These blocks become `copyright` (protected, not rewritten).
- **The nav page, when it is in the spine, is read as `toc` blocks** (kept, protected) so the "nav is kept" test holds. In the output, the first contents list is rebuilt from the real chapters. Other lists such as "List of illustrations" are copied as they are, because dropping them left an empty chapter.
- **PDF header/footer lines become their own blocks** with location `page N (header|footer)`, but only when they are in the top/bottom 10% *and* sit apart from the body (gap or different font size). The reader holds them back until the open paragraph ends, so a paragraph that runs across a page break stays one block. Cleanup then judges these blocks.
- **PDF lines inside a paragraph are kept joined by `\n`.** `cleanup/normalize.py` repairs hyphenation (it needs whole-book word counts) and then joins the lines.
- **A big-font line that contains a URL or domain is not a heading.** Headings are protected, so a promo line in a big font ("Download more free books at ...") could never be removed otherwise.
- Added `Book.reader_log` (for example tiny images skipped) so the cleanup report can list them, and `Chapter.original_title` so the output TOC can show the original title under the rewritten one.

## Cleanup

- Plain blocklist lines match as whole words/phrases (case-insensitive).
- A blocklist hit inside a longer text (more than 3 other words left) removes only the span, even in protected blocks, as the plan's test asks.
- Copyright blocks: only a single-line block whose hit is from the blocklist can be removed.
- "Join our Telegram channel ..." has no domain, so it is a blocklist regex rather than the promo-phrase rule (which needs a domain).
- Repeated short lines in the *body* of PDF pages (watermarks) score 0.85 above 30% of pages, 0.6 for 10-30%.
- An EPUB spine file with under 600 characters where every text block already scores 0.8 or more gets a `promo_file` reason (0.95).

## Chunking

- Oversize paragraphs are split into parts with ids like `c03-b0042~1`, `c03-b0042~2`. The writer joins the parts back into one block.
- The sentence splitter treats `p.m.`-style abbreviations as non-final. That sometimes misses a real sentence end, which only makes a split part a little longer.
- With `--verse keep`, verse blocks are passed through and never sent to the model.

## Checks

- The per-block length ratio is checked only for blocks of 80+ source characters, and never for verse. Short headings and one-word lines give noisy ratios.
- In `--verse both` mode, verse counts double in the chunk length ratio (original lines plus the "In simple words" note).
- A memory-update fallback adds capitalised words seen twice or more as type `thing`, not `character`, so a wrong guess cannot trigger the names-kept repair.

## Checkpoints

- The cache key also includes the judge model and the `--verse` mode, because both change the output.
- The settings hash leaves out the base URL and key, so moving the same model to a new host does not invalidate a run.

## Environment found during the build

- The installed `openai` package is 3.x, which uses `httpx2`. `llm.py` only uses the exception class names, which are the same in 1.x and 3.x. `tests/test_llm.py` imports `httpx2` and falls back to `httpx`.
- The existing local `.env` uses `OPENAI_API_BASE_URL` and `OPENAI_API_KEY`, not the `PLAINREAD_*` names in the plan. I kept the plan's names. The live run (M6) has not happened yet; see "Not done yet".

## Model acceptance evals (added after the plan, on request)

- `plainread eval` runs 10 public-domain passages (4 books, levels A2/B1/B2, 3 with earlier-chapter context) through the real `Rewriter` (same prompts, checks, one repair, memory update) and scores them with deterministic checks. Acceptance bar: 92% (`--min-accuracy` / `PLAINREAD_EVAL_MIN_ACCURACY`). Exit 5 when not accepted.
- Source text in `src/plainread/evals/cases.json` is copied by `tools/build_eval_cases.py`, never retyped. Facts, names, numbers and spoiler lists are hand-written there. `gold.json` holds hand-written correct simplifications.
- **Accuracy is the average of the five category scores**, not the raw share of checks. With raw counting, copying the source unchanged scored ~94%, because meaning and safety checks outnumber level checks. With equal categories, plus "simpler than the source" and "really rewritten" checks, copying scores 83.7% (no continuity) and gold scores 100%. `--self-test` and `tests/test_evals.py` keep both true.
- No model-as-judge: checks are deterministic so results are comparable between users and not circular (a model grading itself).
- Two checks were fixed after the first real run because they were unfair, not to raise the score: a Holmes fact only accepted the plural "women" (the model wrote "any other woman"), and "must be rewritten" fired on a B2 paragraph that was already at B2 level. The self-test was rerun after each fix.
- **Result, gemma4:31b, 2026-11-27:** run 1: 99.5%. `--repeats 3`: 99.7% (2 of 750 checks failed, both a real miss: rare words 7.1% against a 7% cap in one run of carol-marley-dead). Each case took 2-4 s.
- **Added later: translate, verse and continuity cases** (15 cases in all).
  - Translation cases (es A2, fr B1, hi B1) use the same English passages. Facts are written in the target language. Flesch and the English word list do not apply, so "level" there means the text is in the target language, block by block, with sentences up to 1.3 times the English limit.
  - The verse case runs with `--verse both`. The poem lines must come back unchanged, plus an "In simple words:" line. The level checks skip the original poem lines.
  - The continuity case runs 3 chunks of Stave Two through the real `Rewriter.run` loop, with Stave One as starting memory. `run()` takes an optional starting memory, and the checkpoint is optional (the evals keep nothing on disk). It checks the overlap at each chunk edge, that the story so far keeps up, no spoiler in memory, and that no name changes spelling.
- Three checks were loosened after the first real run of the new cases, because Gemma's answers were right and the checks were wrong. Hindi facts now accept names in Latin script ("Marley"), which is common in Hindi writing, and "his name had great value" for "people trusted his name". A quoted money note in Stave Two is no longer treated as dialogue. The "story so far" fact accepts any mention of the clock or the time, not only "twelve". The self-test was rerun after each fix.
- **Result, gemma4:31b, all 15 cases, `--repeats 3`: 99.4%.** The 8 failed checks were all real level misses: rare words just over the cap, and one dialogue paragraph kept almost word for word.
- Still not covered by the evals: languages other than es, fr and hi.

## Whole-book runs (gemma4:31b on Ollama, A2)

- *A Christmas Carol* and *Alice in Wonderland* were converted in full (`tools/fetch_open_books.py` fetches only these two short books, so a run takes minutes). Carol: 39 of 39 chunks passed all checks. Alice: 33 of 35; one real miss (the name "Bill" dropped, so that paragraph kept its original text) and one false alarm (a sentence Carroll himself repeats). Reports are in `docs/book-runs/`.
- The first runs gave 21 "new names in output" warnings that were ordinary words starting a sentence inside or after quotes ("“Maybe it is…”", "you?' Maybe"). The check now treats a word after an opening or closing quote or a dash as a sentence start. Real new words, such as "Exchange" for Dickens's "'Change", are still reported.
- The run report now has a "Passed all checks" line (chunks that passed, on the first try or after one repair), so a whole book gets one number like the evals do.

## Not done yet
- `epubcheck` is not installed here; its optional test skips.
- Opening the fake-model EPUB in Calibre or Apple Books by hand (M5) has not been done.
