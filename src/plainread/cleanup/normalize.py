"""Always-on normalisation: unicode, ligatures, soft hyphens, hyphenation, line joins."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

LIGATURES = {
    "ﬀ": "ff",
    "ﬁ": "fi",
    "ﬂ": "fl",
    "ﬃ": "ffi",
    "ﬄ": "ffl",
    "ﬅ": "st",
    "ﬆ": "st",
}
ZERO_WIDTH = re.compile("[​‌‍⁠﻿]")
SOFT_HYPHEN = "­"
HYPHEN_BREAK = re.compile(r"([A-Za-zÀ-ɏ]+)-\n([a-zß-ɏ]+)")
WORD_RE = re.compile(r"[A-Za-zÀ-ɏ]+(?:-[A-Za-zÀ-ɏ]+)*")


@dataclass
class NormStats:
    ligatures: int = 0
    soft_hyphens: int = 0
    zero_width: int = 0
    hyphen_joins: int = 0
    hyphens_kept: int = 0
    line_joins: int = 0

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def fix_chars(text: str, stats: NormStats) -> str:
    for lig, rep in LIGATURES.items():
        n = text.count(lig)
        if n:
            stats.ligatures += n
            text = text.replace(lig, rep)
    n = text.count(SOFT_HYPHEN)
    if n:
        stats.soft_hyphens += n
        text = text.replace(SOFT_HYPHEN, "")
    zw = len(ZERO_WIDTH.findall(text))
    if zw:
        stats.zero_width += zw
        text = ZERO_WIDTH.sub("", text)
    return unicodedata.normalize("NFC", text)


def word_counts(texts: list[str]) -> Counter:
    """Counts of words and hyphenated words, ignoring forms broken across lines."""
    c: Counter = Counter()
    for t in texts:
        t = HYPHEN_BREAK.sub(" ", t)
        for w in WORD_RE.findall(t):
            c[w.lower()] += 1
    return c


def join_hyphens(text: str, counts: Counter, stats: NormStats) -> str:
    def rep(m: re.Match) -> str:
        a, b = m.group(1), m.group(2)
        joined = (a + b).lower()
        hyph = f"{a}-{b}".lower()
        if counts.get(hyph, 0) > counts.get(joined, 0):
            stats.hyphens_kept += 1
            return f"{a}-{b}"
        stats.hyphen_joins += 1
        return a + b

    return HYPHEN_BREAK.sub(rep, text)


def join_lines(text: str, stats: NormStats) -> str:
    n = text.count("\n")
    if n:
        stats.line_joins += n
    return " ".join(text.split())


def collapse_spaces(text: str) -> str:
    return "\n".join(" ".join(line.split()) for line in text.split("\n")).strip()


KEEP_LINES = {"verse", "toc", "copyright", "epigraph"}


def normalize_book(book, stats: NormStats | None = None):
    """Returns (book, stats). Mutates a copy the caller passes in."""
    stats = stats or NormStats()
    blocks = list(book.all_blocks())
    for b in blocks:
        b.text = fix_chars(b.text, stats)
        if b.html:
            b.html = fix_chars(b.html, stats)
    counts = word_counts([b.text for b in blocks])
    for b in blocks:
        if "-\n" in b.text:
            b.text = join_hyphens(b.text, counts, stats)
        if book.source_format == "pdf" and b.kind not in KEEP_LINES:
            b.text = join_lines(b.text, stats)
        else:
            b.text = collapse_spaces(b.text)
    return book, stats
