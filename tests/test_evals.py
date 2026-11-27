"""The eval must be fair (a correct answer scores 100%) and strict (copying the text fails)."""

import pytest
from typer.testing import CliRunner

from plainread import evals
from plainread.cli import app
from plainread.config import load_settings

from .fakes import FakeLLM, parse_source

pytest.importorskip("wordfreq")
pytest.importorskip("textstat")

GOLD = evals.load_gold()
CASES = evals.load_cases()
BY_FIRST_BLOCK = {c["blocks"][0]: GOLD[c["id"]] for c in CASES}


class ReplayLLM(FakeLLM):
    """Answers each rewrite with a transform of the gold text (or the source)."""

    def __init__(self, transform=None, use_source=False):
        super().__init__()
        self.transform = transform or (lambda texts: texts)
        self.use_source = use_source

    def _rewrite(self, messages):
        blocks = parse_source(messages[1]["content"])
        self.calls.append(
            {
                "kind": "rewrite",
                "first": blocks[0][0],
                "repair": len(messages) > 2,
                "messages": messages,
            }
        )
        texts = [t for _, t in blocks] if self.use_source else BY_FIRST_BLOCK[blocks[0][1]]
        texts = self.transform(list(texts))
        return "\n".join(f"[[{bid}]]\n{t}" for (bid, _), t in zip(blocks, texts)), {}


def run(llm, **kw):
    return evals.run_evals(load_settings(env={}), llm, **kw)


def test_case_file_is_sane():
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)) >= 10
    assert set(GOLD) == set(ids)
    for c in CASES:
        assert len(GOLD[c["id"]]) == len(c["blocks"]), c["id"]
        assert c["level"] in ("A2", "B1", "B2")
    assert {c["level"] for c in CASES} == {"A2", "B1", "B2"}
    assert sum(1 for c in CASES if c.get("context")) >= 3


def test_facts_are_grounded_in_the_source():
    """Every meaning and safety check passes on the original text: the facts are really there."""
    for c in CASES:
        for ch in evals.score_case(c, c["blocks"]):
            if ch.category in ("meaning", "safety"):
                assert ch.passed, (c["id"], ch.id, ch.detail)


def test_self_test():
    res = evals.self_test()
    assert res["gold"].accuracy == 100.0
    assert res["source_unchanged"].accuracy < evals.DEFAULT_MIN_ACCURACY - 5


def test_gold_through_pipeline_scores_100():
    r = run(ReplayLLM())
    failed = [(c.case_id, ch.id, ch.detail) for c in r.cases for ch in c.checks if not ch.passed]
    assert failed == []
    assert r.accuracy == 100.0 and r.accepted
    assert set(r.by_category()) == set(evals.CATEGORIES)


def test_copying_the_text_is_not_accepted():
    r = run(ReplayLLM(use_source=True))
    assert not r.accepted
    assert r.by_category()["level"][0] / r.by_category()["level"][1] < 0.5


def test_dropping_detail_costs_meaning_points():
    def half(texts):
        return [" ".join(t.split()[: max(3, len(t.split()) // 2)]) for t in texts]

    r = run(ReplayLLM(transform=half))
    p, t = r.by_category()["meaning"]
    assert p < t
    assert r.accuracy < 100


def test_spoilers_are_caught():
    r = run(
        ReplayLLM(
            transform=lambda ts: (
                [ts[0] + " Later, Tiny Tim and Mr. Darcy and the Queen came too."] + ts[1:]
            )
        )
    )
    spoiler_fails = [
        c.case_id
        for c in r.cases
        for ch in c.checks
        if ch.id.startswith("no_spoilers") and not ch.passed
    ]
    assert {"carol-marley-dead", "pride-opening", "alice-tired"} <= set(spoiler_fails)


def test_repeating_previous_text_is_caught():
    def repeat(texts):
        return texts

    case = next(c for c in CASES if c["id"] == "alice-down-the-hole")
    prev = case["context"]["previous_text"]
    checks = evals.score_case(case, [prev + " " + GOLD[case["id"]][0], GOLD[case["id"]][1]])
    assert not next(ch for ch in checks if ch.id == "no_repeat_of_previous_text").passed


def test_report_and_repeats(tmp_path):
    r = run(ReplayLLM(), case_ids=["alice-tired", "holmes-the-woman"], repeats=2)
    assert len(r.cases) == 4
    md, js = evals.write_report(r, tmp_path)
    text = md.read_text()
    assert "Accuracy: 100.0%" in text and "ACCEPTED" in text and "## Outputs" in text
    assert js.exists()


def test_unknown_case():
    with pytest.raises(evals.EvalSetupError):
        evals.load_cases(["nope"])


def test_cli_self_test():
    r = CliRunner().invoke(app, ["eval", "--self-test"])
    assert r.exit_code == 0, r.output
    assert "Eval self-test: OK" in r.output
