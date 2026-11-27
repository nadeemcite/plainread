"""Live test against the real model. Skipped unless PLAINREAD_LIVE_TEST=1 and env vars are set.

PLAINREAD_LIVE_TEST=1 pytest tests/test_live.py -s
"""

import os
import re

import pytest

from plainread.checks import RECAP_PHRASES
from plainread.chunking import split_sentences
from plainread.config import load_settings
from plainread.llm import LLMClient
from plainread.memory import overlap_tail
from plainread.pipeline import run_convert

from .conftest import FIX

pytestmark = pytest.mark.skipif(
    os.environ.get("PLAINREAD_LIVE_TEST") != "1", reason="set PLAINREAD_LIVE_TEST=1 to run"
)


def _avg_sentence_len(texts):
    sents = [s for t in texts for s in split_sentences(" ".join(t.split()))]
    return sum(len(s.split()) for s in sents) / max(1, len(sents))


def test_live_sample(tmp_path):
    s = load_settings()
    s.require_api()
    llm = LLMClient(s)
    # Start at Stave One: skip the Gutenberg front matter so the sample is story text.
    from plainread.chunking import make_chunks
    from plainread.pipeline import prepare

    prep = prepare(FIX / "christmas_carol.epub", s)
    stave_start = next(c.index for c in prep.chunks if c.chapter_title.startswith("STAVE ONE"))
    res = run_convert(
        FIX / "christmas_carol.epub",
        s,
        llm,
        out_dir=tmp_path / "out",
        sample=stave_start + 1,
        say=print,
    )
    recs = [r for r in res.run.records if r["chunk_index"] >= stave_start]
    assert len(recs) == 2
    for r in recs:
        assert r["checks"]["passed"], r["checks"]["problems"]
        assert not r["checks"]["needs_review"], r["checks"]
    out_texts = [t for r in recs for t in r["output"].values()]
    joined = "\n".join(out_texts)
    assert "Scrooge" in joined and "Marley" in joined
    src_chunks = [
        c
        for c in make_chunks(prep.book, s.max_chunk_tokens)
        if c.index in {r["chunk_index"] for r in recs}
    ]
    src_texts = [b.text for c in src_chunks for b in c.blocks]
    assert _avg_sentence_len(out_texts) < _avg_sentence_len(src_texts)
    low = joined.lower()
    src_low = "\n".join(src_texts).lower()
    for ph in RECAP_PHRASES:
        assert not (re.search(r"\b" + re.escape(ph) + r"\b", low) and ph not in src_low), ph
    # The second chunk does not start with the previous chunk's tail.
    prev_text = "\n".join(recs[0]["output"][i] for i in recs[0]["block_ids"])
    tail_first = split_sentences(overlap_tail(prev_text))[0]
    assert not recs[1]["output"][recs[1]["block_ids"][0]].startswith(tail_first)
    try:
        import textstat

        assert textstat.flesch_reading_ease(joined) > textstat.flesch_reading_ease(
            "\n".join(src_texts)
        )
    except ImportError:
        pass
