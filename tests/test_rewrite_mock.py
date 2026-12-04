import re

import pytest

from plainread import prompts
from plainread.checkpoint import Checkpoint, chunk_cache_keys
from plainread.chunking import make_chunks, split_sentences
from plainread.cleanup import run_cleanup
from plainread.config import load_settings
from plainread.memory import overlap_tail
from plainread.rewrite import NOT_SIMPLIFIED, Rewriter, apply_outputs

from .fakes import Crash, FakeLLM, _section


@pytest.fixture(scope="module")
def setup(carol):
    s = load_settings(env={})
    book, _ = run_cleanup(carol, s)
    chunks = make_chunks(book, s.max_chunk_tokens)
    return s, book, chunks


def run(setup, tmp_path, fake, resume=False, sample=None, settings=None):
    s, book, chunks = setup
    s = settings or s
    keys = chunk_cache_keys(chunks, s, prompts.versions())
    ck = Checkpoint(
        tmp_path / ".plainread", book.source_sha256, s.settings_hash(prompts.versions())
    )
    ck.ensure()
    rw = Rewriter(book, chunks, s, fake, ck, keys)
    return rw.run(resume=resume, sample=sample), ck


def test_full_run_all_blocks_in_order(setup, tmp_path):
    s, book, chunks = setup
    res, _ = run(setup, tmp_path, FakeLLM())
    expected = [i for c in chunks for i in c.block_ids]
    assert list(res.outputs) == expected
    out_book = apply_outputs(book, res.outputs)
    ids = [b.id for b in out_book.all_blocks()]
    assert ids == [b.id for b in book.all_blocks()]  # every block once, in order
    rewritten = [b for b in out_book.all_blocks() if b.rewrite and b.text.strip()]
    assert all(b.text == b.text.upper() for b in rewritten)
    assert res.needs_review == []
    stave = next(c for c in out_book.chapters if c.original_title == "STAVE ONE.")
    assert stave.title == "STAVE ONE."


def test_no_spoilers(setup, tmp_path):
    _, _, chunks = setup
    fake = FakeLLM()
    run(setup, tmp_path, fake)
    prompts_by_chunk = {}
    first_ids = {c.blocks[0].id: c.index for c in chunks}
    for call in fake.calls:
        if call["kind"] == "rewrite" and not call["repair"]:
            prompts_by_chunk[first_ids[call["first"]]] = "\n".join(
                m["content"] for m in call["messages"]
            )
    memory_prompts = [c for c in fake.calls if c["kind"] == "memory"]
    assert len(prompts_by_chunk) == len(chunks) == len(memory_prompts)

    # Needles: long sentences that appear only in one chunk's source.
    sent_chunk: dict[str, set[int]] = {}
    for c in chunks:
        for b in c.blocks:
            for sent in split_sentences(" ".join(b.text.split())):
                if len(sent.split()) >= 10:
                    sent_chunk.setdefault(sent, set()).add(c.index)
    needles = [(s, next(iter(ix))) for s, ix in sent_chunk.items() if len(ix) == 1]
    assert len(needles) > 100
    for n, prompt in prompts_by_chunk.items():
        low = prompt.lower()
        for sent, owner in needles:
            if owner > n:
                assert sent.lower() not in low, f"chunk {n} prompt contains text from chunk {owner}"
    # Memory prompts for chunk N see nothing from later chunks either.
    for i, call in enumerate(memory_prompts, 1):
        low = call["messages"][0]["content"].lower()
        for sent, owner in needles:
            if owner > i:
                assert sent.lower() not in low


def test_boundary_overlap(setup, tmp_path):
    _, _, chunks = setup
    fake = FakeLLM(repeat_last={chunks[3].blocks[0].id}, repeat_overlap={chunks[5].blocks[0].id})
    res, _ = run(setup, tmp_path, fake)
    first_ids = {c.blocks[0].id: c.index for c in chunks}
    calls = {
        first_ids[c["first"]]: c for c in fake.calls if c["kind"] == "rewrite" and not c["repair"]
    }
    for c in chunks[1:]:
        prev = chunks[c.index - 2]
        prev_text = "\n".join(res.outputs[i] for i in prev.block_ids)
        tail = overlap_tail(prev_text)
        prompt_tail = _section(calls[c.index]["messages"][1]["content"], "previous_text").split(
            "\n", 1
        )[1]
        assert prompt_tail.strip() == tail
        first_out = res.outputs[c.block_ids[0]]
        tail_first = split_sentences(tail)[0]
        assert not first_out.startswith(tail_first)
    # One repeated sentence: stripped, no repair.
    rec = res.records[3]
    assert any("overlap repeat" in s for s in rec["checks"]["stripped"])
    assert rec["attempts"] == 1 and rec["checks"]["passed"]
    # The whole tail (3 sentences, more than 2): repaired.
    rec = res.records[5]
    assert rec["attempts"] == 2 and rec["checks"]["passed"]


def test_resume_after_crash(setup, tmp_path):
    _, _, chunks = setup
    clean, _ = run(setup, tmp_path / "clean", FakeLLM())

    with pytest.raises(Crash):
        run(setup, tmp_path / "r", FakeLLM(crash_at=chunks[3].blocks[0].id))
    fake2 = FakeLLM()
    res, _ = run(setup, tmp_path / "r", fake2, resume=True)
    assert res.reused == 3
    done_first = {c.blocks[0].id for c in chunks[:3]}
    assert not (done_first & set(fake2.rewrite_firsts))
    assert fake2.rewrite_firsts[0] == chunks[3].blocks[0].id
    assert res.outputs == clean.outputs
    assert [r["memory_after"] for r in res.records] == [r["memory_after"] for r in clean.records]


def test_corrupt_last_chunk_is_redone(setup, tmp_path):
    _, _, chunks = setup
    run(setup, tmp_path, FakeLLM(), sample=4)
    s, book, _ = setup
    ck = Checkpoint(
        tmp_path / ".plainread", book.source_sha256, s.settings_hash(prompts.versions())
    )
    ck.chunk_path(4).write_text("{broken")
    fake = FakeLLM()
    res, _ = run(setup, tmp_path, fake, resume=True, sample=5)
    assert res.reused == 3
    assert fake.rewrite_firsts == [chunks[3].blocks[0].id, chunks[4].blocks[0].id]


def test_repair_then_pass(setup, tmp_path):
    _, _, chunks = setup
    key = chunks[1].blocks[0].id
    fake = FakeLLM(drop_tag_once={key})
    res, _ = run(setup, tmp_path, fake, sample=3)
    rec = res.records[1]
    assert rec["attempts"] == 2 and rec["checks"]["passed"] and not rec["checks"]["needs_review"]
    repairs = [c for c in fake.calls if c["kind"] == "rewrite" and c["repair"]]
    assert len(repairs) == 1
    assert "missing tags" in repairs[0]["messages"][-1]["content"]


def test_two_failures_needs_review(setup, tmp_path):
    _, _, chunks = setup
    key = chunks[1].blocks[0].id
    res, _ = run(setup, tmp_path, FakeLLM(drop_tag_always={key}), sample=3)
    rec = res.records[1]
    assert rec["checks"]["needs_review"] and rec["attempts"] == 2
    missing = chunks[1].block_ids[-1]
    assert res.outputs[missing].startswith(NOT_SIMPLIFIED)
    assert len(res.needs_review) == 1
    assert len(res.records) == 3  # the run carried on


def test_recap_phrase_repaired(setup, tmp_path):
    _, _, chunks = setup
    key = chunks[2].blocks[0].id
    res, _ = run(setup, tmp_path, FakeLLM(recap={key}), sample=3)
    rec = res.records[2]
    assert rec["attempts"] == 2 and rec["checks"]["passed"]
    assert "as we saw" not in res.outputs[chunks[2].block_ids[0]].lower()


def test_context_too_long_splits(setup, tmp_path):
    _, _, chunks = setup
    res, _ = run(setup, tmp_path, FakeLLM(context_limit_blocks=4), sample=4)
    for c in chunks[:4]:
        for bid in c.block_ids:
            assert bid in res.outputs and not res.outputs[bid].startswith(NOT_SIMPLIFIED)
    assert any("split in half" in w for r in res.records for w in r["checks"]["warnings"])


def test_bad_memory_json_fallback(setup, tmp_path):
    res, _ = run(setup, tmp_path, FakeLLM(bad_json_always=True), sample=2)
    rec = res.records[0]
    assert any("memory update failed" in w for w in rec["checks"]["warnings"])
    assert rec["memory_after"]["story_so_far"] == "This is the start of the book."


def test_glossary_names_fixed(setup, tmp_path):
    res, _ = run(setup, tmp_path, FakeLLM(), sample=6)
    terms = res.records[-1]["memory_after"]["glossary"]["terms"]
    scrooge = [t for t in terms if t["source"] == "Scrooge"]
    assert len(scrooge) == 1 and scrooge[0]["render"] == "Scrooge"
    renders = {}
    for r in res.records:
        for t in r["memory_after"]["glossary"]["terms"]:
            renders.setdefault(t["source"], set()).add(t["render"])
    assert all(len(v) == 1 for v in renders.values())


def test_prompts_have_no_secrets(setup, tmp_path):
    s = load_settings(
        env={
            "PLAINREAD_API_KEY": "sk-very-secret-999",
            "PLAINREAD_BASE_URL": "http://10.1.2.3:8000/v1",
        }
    )
    fake = FakeLLM()
    _, ck = run(setup, tmp_path, fake, sample=2, settings=s)
    blob = "\n".join(m["content"] for c in fake.calls for m in c["messages"])
    assert "sk-very-secret" not in blob and "10.1.2.3" not in blob
    for f in ck.dir.rglob("*"):
        if f.is_file():
            t = f.read_text(errors="ignore")
            assert "sk-very-secret" not in t and "10.1.2.3" not in t


def test_first_chunk_prompt_defaults(setup, tmp_path):
    fake = FakeLLM()
    run(setup, tmp_path, fake, sample=1)
    user = fake.calls[0]["messages"][1]["content"]
    assert "This is the start of the book." in user
    assert re.search(r"<previous_text>\n.*\n\(none\)\n</previous_text>", user)


class BudgetLLM(FakeLLM):
    """Records the max_tokens each kind of call was given."""

    def __init__(self):
        super().__init__()
        self.budgets: list[tuple[str, int]] = []

    def chat(self, messages, **kw):
        kind = "memory" if messages[0]["content"].startswith("You keep reading") else "rewrite"
        self.budgets.append((kind, kw.get("max_tokens")))
        return super().chat(messages, **kw)


def test_output_budgets_are_configurable(setup, tmp_path):
    base, memory_base = BudgetLLM(), 1200
    run(setup, tmp_path / "a", base, sample=1)
    s = load_settings(env={}, max_output_factor=2.0, memory_max_tokens=2000)
    wide = BudgetLLM()
    run(setup, tmp_path / "b", wide, sample=1, settings=s)
    assert base.budgets[1] == ("memory", memory_base)
    assert wide.budgets == [("rewrite", base.budgets[0][1] * 2), ("memory", 2000)]
