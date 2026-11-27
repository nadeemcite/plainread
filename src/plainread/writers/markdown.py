"""Markdown writer. Images go in an images/ folder next to the file."""

from __future__ import annotations

from pathlib import Path

from ..checkpoint import atomic_write_bytes, atomic_write_text
from . import OutputInfo, asset_names, output_title, split_verse_note, toc_entries


def _md_escape_line(line: str) -> str:
    # Keep text readable; only guard characters that would start markdown syntax.
    if line[:1] in "#>|" or line.startswith(("- ", "* ", "+ ")):
        return "\\" + line
    return line


def book_markdown(book, info: OutputInfo, image_prefix: str = "") -> str:
    img_map = asset_names(book.assets)
    out = [f"# {output_title(book.title, info)}", ""]
    if book.authors:
        out += [f"*{', '.join(book.authors)}*", ""]
    if book.cover_image in img_map:
        out += [f"![Cover]({image_prefix}{img_map[book.cover_image]})", ""]
    if info.notice:
        for p in info.notice.split("\n\n"):
            out += [f"> {p}", ""]
    out += ["## Contents", ""]
    for _cid, title, orig in toc_entries(book):
        out.append(f"- {title}" + (f" *({orig})*" if orig else ""))
    out.append("")
    first_toc_chapter = next(
        (c.id for c in book.chapters if any(b.kind == "toc" for b in c.blocks)), None
    )
    for ch in book.chapters:
        out += [f"## {ch.title}", ""]
        if ch.original_title and ch.original_title != ch.title:
            out += [f"*{ch.original_title}*", ""]
        first_heading_skipped = False
        for b in ch.blocks:
            k = b.kind
            if k == "toc":
                # The first contents list is rebuilt at the top; other lists are copied.
                if ch.id == first_toc_chapter:
                    continue
                out += ["  \n".join(_md_escape_line(x) for x in b.text.split("\n")), ""]
                continue
            if k == "cover" and b.image_ref == book.cover_image:
                continue
            if k == "heading":
                if not first_heading_skipped and b.text.strip() == ch.title.strip():
                    first_heading_skipped = True
                    continue
                lvl = min(max((b.level or 2) + 1, 3), 6)
                out += ["#" * lvl + " " + b.text.replace("\n", " "), ""]
            elif k in ("image", "cover"):
                if b.image_ref in img_map:
                    out += [f"![{b.text}]({image_prefix}{img_map[b.image_ref]})", ""]
            elif k == "separator":
                out += ["* * *", ""]
            elif k == "verse":
                verse, note = split_verse_note(b.text)
                out += ["  \n".join(_md_escape_line(x) for x in verse.split("\n")), ""]
                if note:
                    out += [f"> *In simple words:* {note}", ""]
            elif k in ("epigraph", "quote"):
                out += ["\n".join("> " + x for x in b.text.split("\n")), ""]
            elif k == "list_item":
                out += [f"- {b.text}", ""]
            elif k == "title_page":
                out += [f"**{b.text}**", ""]
            elif k == "caption":
                out += [f"*{b.text}*", ""]
            else:
                out += ["  \n".join(_md_escape_line(x) for x in b.text.split("\n")), ""]
    return "\n".join(out).rstrip() + "\n"


def write_markdown(book, info: OutputInfo, path: Path) -> Path:
    path = Path(path)
    atomic_write_text(path, book_markdown(book, info))
    for src, dst in asset_names(book.assets).items():
        atomic_write_bytes(path.parent / dst, book.assets[src])
    return path
