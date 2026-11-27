from collections import Counter

import pytest

from plainread.cleanup import run_cleanup
from plainread.cleanup.judge import parse_verdict
from plainread.cleanup.normalize import NormStats, fix_chars, join_hyphens, word_counts
from plainread.config import load_settings
from plainread.model import Block, Book, Chapter


def settings(**kw):
    return load_settings(env={}, **kw)


def texts(book):
    return [b.text for b in book.all_blocks()]


@pytest.fixture(scope="module")
def pdf_clean(junk_pdf_book):
    return run_cleanup(junk_pdf_book, settings())


@pytest.fixture(scope="module")
def epub_clean(junk_epub_book):
    return run_cleanup(junk_epub_book, settings())


def test_pdf_furniture_removed(pdf_clean):
    book, report = pdf_clean
    all_text = "\n".join(texts(book))
    assert "OceanofPDF" not in all_text
    zone_left = [
        b for b in book.all_blocks() if "(header)" in b.source_loc or "(footer)" in b.source_loc
    ]
    assert zone_left == []
    for b in book.all_blocks():
        assert not b.text.strip().isdigit()


def test_pdf_inline_watermark_span_only(pdf_clean, junk_pdf_book):
    book, report = pdf_clean
    spans = [i for i in report.items if i.action == "span_removed"]
    assert len(spans) == 1
    para = next(b for b in book.all_blocks() if b.id == spans[0].block_id)
    assert para.text.startswith("Oh! But he was a tight-fisted hand at the grindstone")
    assert "OceanofPDF" not in para.text and "  " not in para.text


def test_pdf_promo_page_removed(pdf_clean):
    book, _ = pdf_clean
    all_text = "\n".join(texts(book))
    assert "example-ebooks" not in all_text
    assert "Telegram" not in all_text


def test_pdf_keeps_real_content(pdf_clean, junk_pdf_book):
    book, _ = pdf_clean
    kinds = Counter(b.kind for b in book.all_blocks())
    assert kinds["cover"] == 1 and kinds["toc"] == 1
    all_text = "\n".join(texts(book))
    assert "www.example.org/maps" in all_text
    assert "A CHRISTMAS CAROL" in all_text  # the title page stays
    # every real (non-zone) paragraph survives
    real = [
        b
        for b in junk_pdf_book.all_blocks()
        if b.kind == "paragraph"
        and "(" not in b.source_loc
        and "example-ebooks" not in b.text
        and "Telegram" not in b.text
    ]
    left = {b.id for b in book.all_blocks()}
    assert all(b.id in left for b in real)


def test_pdf_hyphens_joined(pdf_clean):
    book, report = pdf_clean
    assert report.normalisation.get("hyphen_joins", 0) >= 1
    assert all(
        "-\n" not in t and "\n" not in t
        for b in book.all_blocks()
        if b.kind == "paragraph"
        for t in [b.text]
    )


def test_epub_junk(epub_clean):
    book, report = epub_clean
    all_text = "\n".join(texts(book))
    assert "free-ebooks.example" not in all_text
    kinds = Counter(b.kind for b in book.all_blocks())
    assert kinds["epigraph"] == 2
    assert kinds["toc"] >= 1  # the nav page is kept
    assert kinds["cover"] == 1
    assert "This text is in the public domain." in all_text


def test_hyphenation_rules():
    stats = NormStats()
    counts = word_counts(["A well-known man.", "Nothing here."])
    assert join_hyphens("an exam-\nple", counts, stats) == "an example"
    assert join_hyphens("a well-\nknown face", counts, stats) == "a well-known face"
    counts2 = word_counts(["Every example counts."])
    assert join_hyphens("exam-\nple", counts2, stats) == "example"


def test_ligatures_and_invisible():
    stats = NormStats()
    out = fix_chars("ﬁne ﬂag so­ft ze​ro", stats)
    assert out == "fine flag soft zero"
    assert stats.ligatures == 2 and stats.soft_hyphens == 1 and stats.zero_width == 1


def _mini_book(blocks, fmt="epub"):
    return Book("T", ["A"], "en", None, {}, [Chapter("c01", "Chapter 1", blocks)], fmt, "x")


def test_protected_never_removed_but_span_rule_applies():
    blocks = [
        Block("c01-b0001", "heading", "OceanofPDF.com", protected=True, source_loc="a.xhtml"),
        Block(
            "c01-b0002",
            "epigraph",
            "A long and true line of verse that the author wrote OceanofPDF.com for us all",
            protected=True,
            source_loc="a.xhtml",
        ),
        Block("c01-b0003", "paragraph", "OceanofPDF.com", source_loc="a.xhtml"),
    ]
    book, report = run_cleanup(_mini_book(blocks), settings())
    ids = [b.id for b in book.all_blocks()]
    assert "c01-b0001" in ids and "c01-b0002" in ids and "c01-b0003" not in ids
    epi = next(b for b in book.all_blocks() if b.id == "c01-b0002")
    assert "OceanofPDF" not in epi.text


def test_copyright_single_promo_line_removable():
    blocks = [
        Block(
            "c01-b0001",
            "copyright",
            "Copyright 1900 the author. All rights reserved.",
            protected=True,
        ),
        Block(
            "c01-b0002", "copyright", "Download more free ebooks at www.x-books.com", protected=True
        ),
    ]
    book, _ = run_cleanup(_mini_book(blocks), settings())
    assert [b.id for b in book.all_blocks()] == ["c01-b0001"]


def test_keep_all_removes_nothing(junk_pdf_book):
    book, report = run_cleanup(junk_pdf_book, settings(keep_all=True))
    assert book.block_count() == junk_pdf_book.block_count()
    assert report.removed == []
    assert any(i.action == "keep_all" for i in report.items)
    assert "OceanofPDF" in "\n".join(texts(book))


def test_report_groups_repeats(pdf_clean, tmp_path):
    _, report = pdf_clean
    md_path, js_path = report.write(tmp_path)
    md = md_path.read_text()
    assert "x 6" in md
    assert (
        "## Kept but suspicious" in md and "## Protected blocks" in md and "## Normalisation" in md
    )
    assert js_path.exists()


def test_ambiguous_kept_and_judge():
    blocks = [
        Block("c01-b0001", "paragraph", "Real text of the story goes here and on."),
        Block("c01-b0002", "paragraph", "~~~ ||| ~~~"),  # garbage 0.7: ambiguous
    ]
    book, report = run_cleanup(_mini_book(blocks), settings())
    assert book.block_count() == 2
    assert report.suspicious[0].action == "ambiguous_kept"

    class Judge:
        calls = 0

        def chat(self, messages, **kw):
            Judge.calls += 1
            return "REMOVE scanner noise", {}

    book, report = run_cleanup(_mini_book(blocks), settings(llm_judge=True), llm=Judge())
    assert book.block_count() == 1 and report.judged == 1


def test_parse_verdict():
    assert parse_verdict("REMOVE: it is an ad")[0] == "REMOVE"
    assert parse_verdict("remove. ad")[0] == "REMOVE"
    assert parse_verdict("KEEP real text")[0] == "KEEP"
    assert parse_verdict("I think maybe REMOVE")[0] == "KEEP"
    assert parse_verdict("")[0] == "KEEP"


def test_extra_blocklist(tmp_path):
    f = tmp_path / "bl.txt"
    f.write_text("Scanned by Bob\n")
    blocks = [
        Block("c01-b0001", "paragraph", "Scanned by Bob"),
        Block("c01-b0002", "paragraph", "Story."),
    ]
    book, _ = run_cleanup(_mini_book(blocks), settings(blocklist_file=f))
    assert [b.id for b in book.all_blocks()] == ["c01-b0002"]


def test_carol_loses_nothing(carol):
    book, report = run_cleanup(carol, settings())
    assert book.block_count() == carol.block_count()
