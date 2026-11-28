# Contributing

Thanks for helping. Bug reports, eval cases and model results are all welcome.

## Set up

```bash
git clone https://github.com/nadeemcite/plainread
cd plainread
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,metrics]"
pytest                               # fake model, no network, about a minute
ruff check . && ruff format --check .
plainread eval --self-test           # the eval must still be fair and strict
```

CI runs the same commands on every push and pull request.

## Rules

- **No copyrighted text.** Test fixtures and eval passages come from public-domain books (Project Gutenberg) or are generated. Never add a passage from a book still in copyright, not even a short one.
- **No secrets.** Never commit `.env`, API keys, or private hostnames. Tests use `FakeLLM` (`tests/fakes.py`), never a real API.
- **Keep the text when unsure.** Cleanup changes must not remove real book text. Add a test with the text that must stay.
- If a change to cleanup or chunking output is intended, run `pytest --update-golden` and explain the diff in the pull request.

## Adding eval cases

Eval cases live in `src/plainread/evals/cases.json` and are built by `tools/build_eval_cases.py`, which copies the source text from Gutenberg files so it is never retyped.

1. Add a spec to `SPEC` in `tools/build_eval_cases.py`: the passage, level, names, facts that must survive, and spoiler words that must not appear.
2. Write a correct answer by hand in `src/plainread/evals/gold.json`.
3. Rebuild and check: `python tools/build_eval_cases.py PATH_TO_GUTENBERG_TEXTS`, then `plainread eval --self-test`. The gold answer must score 100% and the unchanged source must fail.
4. Run it against a real model and read the outputs. If a good output fails a check, the check is too strict: fix the check, not the gold answer.

## Sharing model results

Ran `plainread eval --repeats 3` on a model that is not in the README table? Open an issue with the model name, where it ran (Ollama, LM Studio, a hosted API), the accuracy, and the "By category" table from `eval_report.md`.
