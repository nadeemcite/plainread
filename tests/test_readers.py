import copy
import re

import pytest

from plainread.model import Book
from plainread.readers import InputError, read_book

from .conftest import FIX


def test_fixtures_are_small():
    for f in FIX.iterdir():
        assert f.stat().st_size < 2 * 1024 * 1024, f"{f.name} is over 2 MB"


def test_epub_chapters(carol):
    titles = [c.title for c in carol.chapters]
    staves = [t for t in titles if t.startswith("STAVE")]
    assert staves == ["STAVE ONE.", "STAVE TWO.", "STAVE THREE.", "STAVE FOUR.", "STAVE FIVE."]
    assert carol.title.startswith("A Christmas Carol")
    assert carol.authors == ["Charles Dickens"]
    assert carol.language == "en"


def test_epub_cover_and_images(carol):
    assert carol.cover_image and carol.cover_image in carol.assets
    kinds = [b.kind for b in carol.all_blocks()]
    assert kinds.count("cover") == 1
    assert kinds.count("image") >= 8
    for b in carol.all_blocks():
        if b.kind in ("image", "cover"):
            assert b.image_ref in carol.assets
            assert b.rewrite is False


def test_epub_gutenberg_boilerplate_is_copyright(carol):
    lic = carol.chapters[-1]
    assert "LICENSE" in lic.title
    assert lic.is_back_matter
    assert all(b.kind == "copyright" and not b.rewrite for b in lic.blocks)
    first = carol.chapters[0]
    assert any("Project Gutenberg" in b.text and b.kind == "copyright" for b in first.blocks)


def test_epub_toc_protected(carol):
    toc = next(c for c in carol.chapters if c.title == "CONTENTS")
    assert all(b.kind == "toc" and b.protected and not b.rewrite for b in toc.blocks)


def test_epub_first_paragraph(carol):
    stave1 = next(c for c in carol.chapters if c.title == "STAVE ONE.")
    paras = [b for b in stave1.blocks if b.kind == "paragraph"]
    assert paras[0].text.startswith("Marley was dead: to begin with.")
    assert "\n" not in paras[0].text


def test_block_ids_unique(carol):
    ids = [b.id for b in carol.all_blocks()]
    assert len(ids) == len(set(ids))
    assert ids[0] == "c01-b0001"


def test_epub_junk(junk_epub_book):
    b = junk_epub_book
    titles = [c.title for c in b.chapters]
    assert "Stave One" in titles and "Stave Three" in titles
    kinds = [x.kind for x in b.all_blocks()]
    assert "cover" in kinds
    assert "epigraph" in kinds


def test_drm_rejected():
    with pytest.raises(InputError, match="DRM"):
        read_book(FIX / "drm.epub")


def test_scanned_pdf_rejected():
    with pytest.raises(InputError, match="ocrmypdf"):
        read_book(FIX / "scanned.pdf")


def test_missing_and_unsupported(tmp_path):
    with pytest.raises(InputError, match="not found"):
        read_book(tmp_path / "nope.epub")
    f = tmp_path / "x.mobi"
    f.write_bytes(b"x")
    with pytest.raises(InputError, match="Unsupported"):
        read_book(f)
    bad = tmp_path / "bad.epub"
    bad.write_bytes(b"not a zip")
    with pytest.raises(InputError, match="bad zip"):
        read_book(bad)


def test_pdf_chapters(junk_pdf_book):
    titles = [c.title for c in junk_pdf_book.chapters]
    assert "STAVE ONE." in titles and "STAVE TWO." in titles


def test_pdf_cover_and_toc(junk_pdf_book):
    blocks = list(junk_pdf_book.all_blocks())
    assert blocks[0].kind == "cover"
    assert junk_pdf_book.cover_image in junk_pdf_book.assets
    toc = [x for x in blocks if x.kind == "toc"]
    assert len(toc) == 1 and toc[0].protected


def test_pdf_paragraphs_joined(junk_pdf_book):
    body = [
        x for x in junk_pdf_book.all_blocks() if x.kind == "paragraph" and "(" not in x.source_loc
    ]
    assert any(x.text.startswith("Marley was dead") for x in body)
    # A paragraph never starts with a lowercase word (that means a bad split),
    # including across page breaks.
    for x in body:
        assert not x.text[0].islower(), x.text[:60]
    # Lines inside a paragraph are kept for normalize to join.
    assert any("\n" in x.text for x in body)
    # Justified lines must not fuse words together.
    for x in body:
        assert not re.search(r"[A-Za-z]{25,}", x.text), x.text[:80]


def test_pdf_header_footer_zones(junk_pdf_book):
    zones = [
        x
        for x in junk_pdf_book.all_blocks()
        if "(header)" in x.source_loc or "(footer)" in x.source_loc
    ]
    texts = {x.text for x in zones}
    assert "A CHRISTMAS CAROL" in texts
    assert "OceanofPDF.com" in texts
    assert any(t.isdigit() for t in texts)


def test_book_json_roundtrip(carol, tmp_path):
    p = tmp_path / "book.json"
    carol.save(p)
    again = Book.load(p)
    assert again.to_dict() == copy.deepcopy(carol).to_dict()
