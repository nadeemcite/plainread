"""The eval must be fair (a correct answer scores 100%) and strict (copying the text fails)."""

import pytest
from typer.testing import CliRunner

from plainread import evals
from plainread.cli import app
from plainread.config import load_settings

from .fakes import FakeLLM, parse_source

pytest.importorskip("wordfreq")
pytest.importorskip("textstat")

import json

from plainread.memory import Memory, Term

from .fakes import _section

GOLD = evals.load_gold()
CASES = evals.load_cases()
LANG_NAMES = {
    "Spanish": "es",
    "French": "fr",
    "Hindi": "hi",
    "Thai": "th",
    "Hinglish": "hi-latn",
}
KEEP = "+keep"
# (target language [+keep], source block) -> gold text. Translation cases reuse English
# passages, and a "Keep key terms" case has its own gold text.
GOLD_BY_BLOCK = {
    ((c.get("lang") or "en") + (KEEP if c.get("keep_terms") else ""), s): g
    for c in CASES
    for s, g in zip(c["blocks"], GOLD[c["id"]])
}


def _lang(system: str) -> str:
    code = next((code for name, code in LANG_NAMES.items() if f"simple {name}" in system), "en")
    return code + (KEEP if "Keep key terms in English" in system else "")


class ReplayLLM(FakeLLM):
    """Answers each rewrite with a transform of the gold text (or the source)."""

    def __init__(self, transform=None, use_source=False):
        super().__init__()
        self.transform = transform or (lambda texts: texts)
        self.use_source = use_source

    def _rewrite(self, messages):
        blocks = [(b, t.replace("(VERSE)\n", "")) for b, t in parse_source(messages[1]["content"])]
        self.calls.append(
            {
                "kind": "rewrite",
                "first": blocks[0][0],
                "repair": len(messages) > 2,
                "messages": messages,
            }
        )
        lang = _lang(messages[0]["content"])
        texts = [t if self.use_source else GOLD_BY_BLOCK[(lang, t)] for _, t in blocks]
        texts = self.transform(list(texts))
        return "\n".join(f"[[{bid}]]\n{t}" for (bid, _), t in zip(blocks, texts)), {}

    def _memory(self, messages):
        reply, usage = super()._memory(messages)
        data = json.loads(reply)
        part = _section(messages[0]["content"], "part_original")
        told = " ".join(g for (lang, s), g in GOLD_BY_BLOCK.items() if lang == "en" and s in part)
        # Story so far: the gold text of this part (memory keeps the story short, so
        # appending every part would push the newest events out).
        data["story_so_far"] = told or data["story_so_far"]
        # The fake takes every capitalised word as a name; keep only the ones the gold
        # text really uses, as a real model would.
        data["new_terms"] = [t for t in data["new_terms"] if t["source"] in told]
        have = {t["source"] for t in data["new_terms"]}
        for n in sorted({n for c in CASES for n in c["names"]}):
            if n in part and n not in have:  # short names such as "Ada" the fake misses
                data["new_terms"].append(
                    {"source": n, "type": "character", "render": n, "aliases": [], "note": ""}
                )
        return json.dumps(data), usage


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
        if c.get("kind") == "translate":
            continue  # facts are written in the target language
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


def _case(cid):
    return next(c for c in CASES if c["id"] == cid)


def _failed(checks):
    return {ch.id for ch in checks if not ch.passed}


def test_every_case_kind_is_covered():
    kinds = {c.get("kind", "simplify") for c in CASES}
    assert kinds == {"simplify", "translate", "verse", "continuity"}
    assert {c["lang"] for c in CASES if c.get("kind") == "translate"} >= {"es", "fr", "hi"}


def test_english_left_untranslated_fails():
    for c in CASES:
        if c.get("kind") != "translate":
            continue
        failed = _failed(evals.score_case(c, c["blocks"]))
        assert "translated:language" in failed, c["id"]
        # Facts are written in the target language, so English cannot pass them.
        assert any(f.startswith("fact:") for f in failed), c["id"]


def test_names_in_latin_script_are_fine_in_hindi():
    c = _case("carol-marley-dead-hi")
    gold = GOLD[c["id"]][0].replace("मार्ले", "Marley").replace("स्क्रूज", "Scrooge")
    assert _failed(evals.score_case(c, [gold])) == set()


def test_verse_lines_must_stay_and_get_a_plain_meaning():
    c = _case("alice-crocodile-verse")
    gold = GOLD[c["id"]]
    assert _failed(evals.score_case(c, gold)) == set()
    changed = gold[:2] + [gold[2].replace("crocodile\n", "croc\n", 1), gold[3]]
    assert "verse:lines_kept:block3" in _failed(evals.score_case(c, changed))
    no_note = gold[:3] + [gold[3].split("\nIn simple words:")[0]]
    assert "verse:plain_meaning:block4" in _failed(evals.score_case(c, no_note))


def test_repeat_at_a_chunk_edge_is_caught():
    c = _case("carol-stave-two-continuity")
    gold = list(GOLD[c["id"]])
    # Chunk 2 starts at block 4: make it begin with the last sentence of chunk 1.
    gold[3] = "Its quick little beat rang twelve times, and then it stopped. " + gold[3]
    assert "continuity:no_repeat_at_edge1" in _failed(evals.score_case(c, gold))


def test_memory_checks_for_continuity():
    c = _case("carol-stave-two-continuity")
    gold = GOLD[c["id"]]
    terms = [Term(n, "character", n, [], "", 0, 0) for n in c["names"]]
    good = Memory("Scrooge woke at twelve and asked if it was a dream.", "", terms)
    assert _failed(evals.score_case(c, gold, memory=good, memories=[good, good])) == set()
    spoiler = Memory("The Ghost of Christmas Past is coming.", "", terms)
    assert "continuity:no_spoilers_in_memory" in _failed(evals.score_case(c, gold, memory=spoiler))
    renamed = Memory(good.story_so_far, "", [Term("Scrooge", "character", "Mr. S", [], "", 0, 0)])
    assert "continuity:renders_stable" in _failed(
        evals.score_case(c, gold, memory=good, memories=[good, renamed])
    )


def test_continuity_case_runs_the_real_loop():
    llm = ReplayLLM()
    r = run(llm, case_ids=["carol-stave-two-continuity"])
    assert r.accuracy == 100.0
    rewrites = [x for x in llm.calls if x["kind"] == "rewrite" and not x["repair"]]
    assert len(rewrites) == 3
    # Chunk 2 got chunk 1's last rewritten sentence as "already written" context, and the
    # earlier-chapter memory went into the first prompt.
    assert "rang twelve times" in rewrites[1]["messages"][1]["content"]
    assert "Marley's Ghost visited Scrooge" in rewrites[0]["messages"][1]["content"]


def _case(cid):
    return next(c for c in CASES if c["id"] == cid)


def _check(checks, cid):
    return next(ch for ch in checks if ch.id == cid)


@pytest.mark.parametrize(
    "keep_id, full_id",
    [
        ("alice-tired-th-keep", "alice-tired-th"),
        ("carol-marley-dead-hi-keep", "carol-marley-dead-hi"),
        ("carol-marley-dead-hinglish-keep", "carol-marley-dead-hinglish"),
    ],
)
def test_keep_terms_case_fails_a_full_translation(keep_id, full_id):
    # A full translation (no English key terms) must not pass a "Keep key terms" case.
    checks = evals.score_case(_case(keep_id), GOLD[full_id])
    assert not _check(checks, "keep_terms:key_terms_in_english").passed
    checks = evals.score_case(_case(keep_id), GOLD[keep_id])
    assert _check(checks, "keep_terms:key_terms_in_english").passed


def test_thai_words_match_inside_a_line_and_sentence_length_is_skipped():
    case = _case("alice-tired-th")
    checks = evals.score_case(case, GOLD["alice-tired-th"])
    assert all(ch.passed for ch in checks), [ch.id for ch in checks if not ch.passed]
    assert not any(ch.id == "level:sentence_length" for ch in checks)
    # Thai words run together; "กระต่าย" (rabbit) is found inside "กระต่ายขาวตาสีชมพู".
    assert evals.matches("วิ่งมา กระต่ายขาวตาสีชมพูตัวหนึ่ง", ["กระต่าย"])


def test_english_or_hindi_script_is_not_hinglish():
    case = _case("carol-marley-dead-hinglish")
    for wrong in (case["blocks"], GOLD["carol-marley-dead-hi"]):
        checks = evals.score_case(case, wrong)
        assert not _check(checks, "translated:language").passed


@pytest.mark.parametrize(
    "full_id, keep_id",
    [
        ("alice-tired-th", "alice-tired-th-keep"),
        ("carol-marley-dead-hinglish", "carol-marley-dead-hinglish-keep"),
    ],
)
def test_full_translation_case_fails_kept_english_terms(full_id, keep_id):
    # Leaving the story words in English is not a full translation.
    checks = evals.score_case(_case(full_id), GOLD[keep_id])
    assert not _check(checks, "full_translation:terms_translated").passed
    checks = evals.score_case(_case(full_id), GOLD[full_id])
    assert _check(checks, "full_translation:terms_translated").passed
