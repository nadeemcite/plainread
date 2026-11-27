"""Blocks that must never be removed, and the one exception for copyright pages."""

from __future__ import annotations

import re

AUTHOR_SECTIONS = re.compile(
    r"^\s*(preface|foreword|introduction|afterword|acknowledg\w*|dedication|"
    r"about the author|author'?s note|epilogue|prologue|notes|endnotes|footnotes)\b",
    re.I,
)
ALWAYS = {
    "cover",
    "title_page",
    "toc",
    "copyright",
    "heading",
    "separator",
    "image",
    "caption",
    "epigraph",
}


def mark_protected(book) -> None:
    for ch in book.chapters:
        author_section = bool(AUTHOR_SECTIONS.search(ch.title))
        in_author_section = False
        for b in ch.blocks:
            if b.kind in ALWAYS:
                b.protected = True
            if b.kind == "heading":
                in_author_section = bool(AUTHOR_SECTIONS.search(b.text))
            if (author_section or in_author_section) and b.kind not in ("heading",) and b.text:
                # Real author text: protected from removal, still rewritten.
                b.protected = True


def can_remove(block, cand) -> bool:
    if not block.protected:
        return True
    # Copyright/legal pages: only a single line that is a blocklist promo hit.
    if block.kind == "copyright":
        single_line = "\n" not in block.text.strip() and len(block.text) < 200
        return single_line and "blocklist" in cand.rules
    return False
