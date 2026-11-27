"""Detect input format and dispatch to a reader."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from ..model import NO_REWRITE_KINDS, Book, Chapter


class InputError(Exception):
    """Bad input file. CLI maps this to exit code 1."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for part in iter(lambda: f.read(1 << 20), b""):
            h.update(part)
    return h.hexdigest()


def read_book(path: str | Path) -> Book:
    p = Path(path)
    if not p.exists():
        raise InputError(f"File not found: {p}")
    ext = p.suffix.lower()
    if ext == ".epub":
        from .epub import read_epub

        return read_epub(p)
    if ext == ".pdf":
        from .pdf import read_pdf

        return read_pdf(p)
    raise InputError(
        f"Unsupported format {ext or '(none)'}. Plainread reads .pdf and .epub. "
        "Convert other formats to EPUB with Calibre first."
    )


MAIN_CHAPTER_RE = re.compile(
    r"^\s*(chapter|stave|part|book|section|prologue|epilogue|letter|canto|act)\b"
    r"|^\s*[IVXLC]+\.?\s*$|^\s*[IVXLC]+[.:]\s|^\s*\d+[.:]?\s*(\s|$)",
    re.IGNORECASE,
)
TOC_TITLE_RE = re.compile(r"^\s*(table of )?contents\b|^\s*(list of )?illustrations\b", re.I)
SECTION_HEAD_RE = re.compile(
    r"^\s*(preface|foreword|introduction|dedication|prologue|acknowledg|author'?s note)", re.I
)
COPYRIGHT_TITLE_RE = re.compile(
    r"\b(copyright|licen[cs]e|legal notice|all rights reserved)\b", re.I
)


def finalize_book(book: Book) -> Book:
    """Shared post-processing: block ids, front/back matter, rewrite flags."""
    chapters = [c for c in book.chapters if c.blocks]
    first_main = next((i for i, c in enumerate(chapters) if MAIN_CHAPTER_RE.search(c.title)), None)
    last_main = None
    if first_main is not None:
        last_main = max(i for i, c in enumerate(chapters) if MAIN_CHAPTER_RE.search(c.title))

    for ci, ch in enumerate(chapters):
        if first_main is not None and ci < first_main:
            ch.is_front_matter = True
        if TOC_TITLE_RE.search(ch.title):
            for b in ch.blocks:
                if b.kind not in ("image",):
                    b.kind = "toc"
            ch.is_front_matter = ch.is_front_matter or first_main is not None
        if COPYRIGHT_TITLE_RE.search(ch.title):
            for b in ch.blocks:
                if b.kind != "image":
                    b.kind = "copyright"
            if last_main is not None and ci > last_main:
                ch.is_back_matter = True
        if ch.blocks and all(b.kind == "copyright" for b in ch.blocks):
            if last_main is not None and ci > last_main:
                ch.is_back_matter = True
            elif first_main is not None and ci < first_main:
                ch.is_front_matter = True

        # Title page: headings at the very start of front matter, before any paragraph.
        if ch.is_front_matter:
            for b in ch.blocks:
                if b.kind == "heading" and SECTION_HEAD_RE.search(b.text):
                    break
                if b.kind == "heading":
                    b.kind = "title_page"
                elif b.kind in ("image", "separator", "cover", "copyright", "toc"):
                    continue
                else:
                    break

        for bi, b in enumerate(ch.blocks):
            b.id = f"c{ci + 1:02d}-b{bi + 1:04d}"
            if b.kind in NO_REWRITE_KINDS:
                b.rewrite = False
            if b.kind in (
                "cover",
                "title_page",
                "toc",
                "copyright",
                "image",
                "epigraph",
                "heading",
                "caption",
            ):
                b.protected = True
            if b.kind == "separator":
                b.protected = True
        ch.id = f"c{ci + 1:02d}"
    book.chapters = chapters
    return book


def new_chapter(title: str) -> Chapter:
    return Chapter(id="", title=title, blocks=[])
