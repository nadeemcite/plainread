import json
from pathlib import Path

import pytest

from plainread.chunking import base_id, make_chunks, split_oversize, split_sentences
from plainread.cleanup import run_cleanup
from plainread.config import load_settings
from plainread.estimate import make_estimate
from plainread.model import Block, Book, Chapter
from plainread.readers import read_book
from plainread.tokens import estimate_tokens

from .conftest import FIX

GOLDEN = Path(__file__).parent / "golden"


@pytest.fixture(scope="module")
def carol_chunks(carol):
    book, _ = run_cleanup(carol, load_settings(env={}))
    return book, make_chunks(book, 1500)


def test_sentence_splitter():
    s = split_sentences(
        'Mr. Scrooge said "Bah!" He left. J. R. R. Tolkien wrote it, i.e. a book. '
        "Then St. Paul’s bell rang. “Go!” she cried. Dr. Watson came at 5 p.m. Later it ended."
    )
    # "p." in "p.m." is treated as an abbreviation, so no split after it (keeping text is safer).
    assert s == [
        'Mr. Scrooge said "Bah!"',
        "He left.",
        "J. R. R. Tolkien wrote it, i.e. a book.",
        "Then St. Paul’s bell rang.",
        "“Go!” she cried.",
        "Dr. Watson came at 5 p.m. Later it ended.",
    ]
    assert split_sentences("Mrs. Cratchit smiled.") == ["Mrs. Cratchit smiled."]
    assert split_sentences("“What?” said he. “Nothing.”") == ["“What?” said he.", "“Nothing.”"]


def test_no_chunk_crosses_chapter(carol_chunks):
    book, chunks = carol_chunks
    chapter_of = {b.id: ch.id for ch in book.chapters for b in ch.blocks}
    for c in chunks:
        assert {chapter_of[base_id(i)] for i in c.block_ids} == {c.chapter_id}


def test_every_block_once_and_in_order(carol_chunks):
    book, chunks = carol_chunks
    ids = [base_id(i) for c in chunks for i in c.block_ids]
    expected = [b.id for b in book.all_blocks() if b.rewrite and b.text.strip()]
    dedup = list(dict.fromkeys(ids))
    assert dedup == expected
    assert len(set(i for c in chunks for i in c.block_ids)) == sum(len(c.block_ids) for c in chunks)


def test_rewrite_false_never_in_chunks(carol_chunks):
    book, chunks = carol_chunks
    no = {b.id for b in book.all_blocks() if not b.rewrite}
    assert not ({base_id(i) for c in chunks for i in c.block_ids} & no)


def test_chunk_sizes(carol_chunks):
    _, chunks = carol_chunks
    for c in chunks:
        assert c.tokens <= 1500 * 1.25 + 200
    # paragraphs below the limit are never split
    assert all("~" not in i for c in chunks for i in c.block_ids)


def test_headings_go_with_following_text(carol_chunks):
    _, chunks = carol_chunks
    for c in chunks:
        assert c.blocks[-1].kind != "heading"


def _book(blocks):
    return Book("T", ["A"], "en", None, {}, [Chapter("c01", "Chapter 1", blocks)], "epub", "x")


def test_oversize_paragraph_splits_at_sentences():
    sent = "Scrooge walked to Mr. Fezziwig and said hello to him again. "
    b = Block("c01-b0001", "paragraph", (sent * 120).strip())
    parts = split_oversize(b, 300)
    assert len(parts) > 1
    for p in parts:
        assert p.text.endswith(".")
        assert p.text.startswith("Scrooge")
        assert estimate_tokens(p.text) <= 300
    assert " ".join(p.text for p in parts) == b.text
    assert [p.id for p in parts][0] == "c01-b0001~1"


def test_oversize_avoids_cut_inside_quotes():
    text = ("He spoke. " * 10) + "“" + ("This is said. " * 20) + "End.” " + ("Then more. " * 10)
    # The quoted run is ~85 tokens, so a 150-token limit leaves room to cut around it.
    parts = split_oversize(Block("x", "paragraph", text.strip()), 150)
    assert len(parts) > 1
    for p in parts:
        assert p.text.count("“") == p.text.count("”"), p.text
    assert " ".join(p.text for p in parts) == text.strip()


def test_small_tail_merges():
    blocks = [Block(f"c01-b{i:04d}", "paragraph", "word " * 400) for i in range(1, 4)]
    blocks.append(Block("c01-b0004", "paragraph", "short end."))
    chunks = make_chunks(_book(blocks), 1500)
    assert chunks[-1].block_ids[-1] == "c01-b0004"
    assert all(len(c.blocks) > 1 or c.blocks[0].id != "c01-b0004" for c in chunks)


def test_verse_keep_excluded():
    blocks = [
        Block("c01-b0001", "verse", "Line one\nLine two"),
        Block("c01-b0002", "paragraph", "Text."),
    ]
    assert make_chunks(_book(blocks), 1500, "keep")[0].block_ids == ["c01-b0002"]
    assert make_chunks(_book(blocks), 1500, "both")[0].block_ids == ["c01-b0001", "c01-b0002"]


def test_estimate_text(carol_chunks):
    book, chunks = carol_chunks
    est = make_estimate(book, chunks, load_settings(env={}))
    t = est.text()
    for label in (
        "Book:",
        "After cleanup:",
        "Chunks:",
        "Model calls:",
        "Tokens (est.):",
        "Time (est.):",
        "Cost (est.):",
    ):
        assert label in t
    assert est.chunks == len(chunks)


@pytest.mark.parametrize("name", ["junk.pdf", "junk.epub", "christmas_carol.epub"])
def test_golden(name, update_golden):
    raw = read_book(FIX / name)
    book, report = run_cleanup(raw, load_settings(env={}))
    chunks = make_chunks(book, 1500)
    data = {
        "cleanup_report": report.to_dict(),
        "chunks": [c.to_dict() for c in chunks],
    }
    GOLDEN.mkdir(exist_ok=True)
    path = GOLDEN / f"{name}.json"
    text = json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True)
    if update_golden or not path.exists():
        path.write_text(text, encoding="utf-8")
    assert json.loads(path.read_text(encoding="utf-8")) == json.loads(text), (
        f"{name} differs from tests/golden. Run pytest --update-golden if the change is intended."
    )
