# Notes (agent decision log)

Changes from PLAN.md and why.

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
- Not covered yet: translation (`--lang`), verse, and whole-book continuity across many chunks.

## Not done yet

- **Full-book live run:** the evals ran on the real model, but no full `convert` of a book has. The README "after" sample is hand-written and labelled as such.
- `epubcheck` is not installed here; its optional test skips.
- Opening the fake-model EPUB in Calibre or Apple Books by hand (M5) has not been done.
