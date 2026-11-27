"""URL/domain regexes, promo phrases, page-number patterns, blocklist loading."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

TLDS = (
    "com|net|org|info|io|ru|me|club|xyz|site|online|top|example|co|us|uk|in|to|cc|biz|pub|"
    "ws|tk|pw|su|link|store|app|dev|book|books"
)
URL_RE = re.compile(
    r"(?:https?://\S+|www\.[\w.-]+(?:/\S*)?|\b(?:[a-z0-9][a-z0-9-]*\.)+(?:"
    + TLDS
    + r")\b(?:/\S*)?)",
    re.IGNORECASE,
)
PROMO_RE = re.compile(
    r"\b(download|free\s+e-?books?|visit|telegram|whatsapp\s+group|join\s+our|for\s+more\s+books)\b",
    re.IGNORECASE,
)

ROMAN_RE = re.compile(
    r"^(?=[ivxlcdm]+$)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$", re.I
)
PAGE_NUM_RES = [
    re.compile(r"^\s*(?:page\s+)?[-–—]?\s*(\d{1,4})\s*[-–—]?\s*$", re.I),
    re.compile(r"^\s*(\d{1,4})\s*[|•·]\s*\S.{0,80}$"),
    re.compile(r"^.{1,80}\S\s*[|•·]\s*(\d{1,4})\s*$"),
    re.compile(r"^\s*(\d{1,4})\s+of\s+\d{1,4}\s*$", re.I),
]


def page_number_of(text: str) -> int | None:
    t = text.strip()
    for rx in PAGE_NUM_RES:
        m = rx.match(t)
        if m:
            return int(m.group(1))
    return None


def is_roman_page(text: str) -> bool:
    t = text.strip().rstrip(".")
    return 0 < len(t) <= 7 and bool(ROMAN_RE.match(t))


def normalise_line(text: str) -> str:
    """For repetition counting: lowercase, digits to #, collapse whitespace."""
    t = re.sub(r"\d", "#", text.lower())
    return " ".join(t.split())


def letter_ratio(text: str) -> float:
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 1.0
    return sum(c.isalpha() for c in chars) / len(chars)


def url_share(text: str) -> float:
    """Fraction of non-space characters that are inside URLs/domains."""
    total = len(re.sub(r"\s", "", text))
    if not total:
        return 0.0
    covered = sum(len(m.group(0)) for m in URL_RE.finditer(text))
    return covered / total


@dataclass
class Pattern:
    source: str
    regex: re.Pattern


def _compile(line: str) -> Pattern | None:
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    if line.startswith("re:"):
        return Pattern(line, re.compile(line[3:], re.IGNORECASE))
    esc = re.escape(line)
    left = r"(?<![\w])" if line[0].isalnum() else ""
    right = r"(?![\w])" if line[-1].isalnum() else ""
    return Pattern(line, re.compile(left + esc + right, re.IGNORECASE))


def load_blocklist(extra_file: Path | None = None) -> list[Pattern]:
    text = (
        resources.files("plainread.cleanup").joinpath("blocklist.txt").read_text(encoding="utf-8")
    )
    lines = text.splitlines()
    if extra_file:
        lines += Path(extra_file).read_text(encoding="utf-8").splitlines()
    pats = [_compile(x) for x in lines]
    return [p for p in pats if p is not None]
