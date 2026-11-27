"""Output writers and shared helpers."""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass

NOT_SIMPLIFIED = "[not simplified]"


@dataclass
class OutputInfo:
    level: str | None  # None for a cleanup-only book
    language_code: str  # output dc:language
    language_name: str | None  # None in English mode
    model: str | None
    notice: str | None  # front-page notice text (may hold two paragraphs)
    sample: bool = False


def output_title(title: str, info: OutputInfo) -> str:
    if info.level is None:
        return f"{title} (Plainread cleaned)"
    extra = f", {info.language_name}" if info.language_name else ""
    s = " sample" if info.sample else ""
    return f"{title} (Plainread {info.level}{extra}{s})"


def safe_filename(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", name)
    name = " ".join(name.split()).strip(". ")
    return name[:180] or "book"


def english_notice(title: str, authors: list[str], level: str, model: str) -> str:
    who = " and ".join(authors) if authors else "an unknown author"
    return (
        f"This is a simplified version of {title} by {who}, rewritten in easy English at "
        f"level {level} by Plainread using the {model} model. It is not the original text. "
        "Some of the author's style is lost."
    )


def translated_notice_en(
    title: str, authors: list[str], level: str, model: str, language: str
) -> str:
    who = " and ".join(authors) if authors else "an unknown author"
    return (
        f"This is a simplified {language} version of {title} by {who}, rewritten at level "
        f"{level} by Plainread using the {model} model. It is not the original text. "
        "Some of the author's style is lost."
    )


def asset_names(assets: dict[str, bytes]) -> dict[str, str]:
    """Source asset path -> unique 'images/<name>' path in the output."""
    out: dict[str, str] = {}
    used: set[str] = set()
    for src in assets:
        base = posixpath.basename(src) or "image"
        name = base
        n = 1
        while name.lower() in used:
            stem, dot, ext = base.rpartition(".")
            name = f"{stem or base}-{n}{dot}{ext}" if dot else f"{base}-{n}"
            n += 1
        used.add(name.lower())
        out[src] = f"images/{name}"
    return out


MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}


def media_type(path: str) -> str:
    ext = posixpath.splitext(path)[1].lower()
    return MEDIA_TYPES.get(ext, "application/octet-stream")


def split_verse_note(text: str) -> tuple[str, str | None]:
    """Verse in 'both' mode: original lines, then 'In simple words: ...'."""
    m = re.search(r"(?im)^\s*In simple words:\s*", text)
    if not m:
        return text, None
    return text[: m.start()].rstrip(), text[m.end() :].strip()


def toc_entries(book) -> list[tuple[str, str, str | None]]:
    """(chapter id, title, original title if different)."""
    out = []
    for ch in book.chapters:
        orig = ch.original_title if ch.original_title and ch.original_title != ch.title else None
        out.append((ch.id, ch.title, orig))
    return out
