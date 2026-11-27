"""One self-contained HTML file with images inlined as base64."""

from __future__ import annotations

import base64
from html import escape
from pathlib import Path

from ..checkpoint import atomic_write_text
from . import OutputInfo, asset_names, media_type, output_title
from .epub import CSS, chapter_body, contents_page_html


def book_html(book, info: OutputInfo) -> str:
    lang = info.language_code or book.language or "en"
    names = asset_names(book.assets)
    data_uris = {
        src: f"data:{media_type(dst)};base64,{base64.b64encode(book.assets[src]).decode()}"
        for src, dst in names.items()
    }
    title = output_title(book.title, info)
    parts = [f"<header><h1>{escape(title)}</h1>"]
    if book.authors:
        parts.append(f"<p><em>{escape(', '.join(book.authors))}</em></p>")
    parts.append("</header>")
    if book.cover_image in data_uris:
        parts.append(
            f'<div class="cover"><img src="{data_uris[book.cover_image]}" alt="Cover"/></div>'
        )
    if info.notice:
        paras = "".join(f"<p>{escape(p)}</p>" for p in info.notice.split("\n\n"))
        parts.append(f'<div class="notice">{paras}</div>')
    parts.append(contents_page_html(book).replace('.xhtml"', '"').replace('href="', 'href="#'))
    for ch in book.chapters:
        blocks = [
            b for b in ch.blocks if not (b.kind == "cover" and b.image_ref == book.cover_image)
        ]
        view = type(ch)(
            ch.id, ch.title, blocks, ch.is_front_matter, ch.is_back_matter, ch.original_title
        )
        body, _ = chapter_body(view, data_uris, None, use_html=True)
        parts.append(f'<section id="{ch.id}">{body or f"<h2>{escape(ch.title)}</h2>"}</section>')
    style = CSS + "\nbody { max-width: 40em; margin: 2em auto; padding: 0 1em; }\n"
    return (
        f'<!DOCTYPE html>\n<html lang="{lang}"><head><meta charset="utf-8"/>'
        '<meta name="viewport" content="width=device-width, initial-scale=1"/>'
        f"<title>{escape(title)}</title><style>{style}</style></head>\n<body>\n"
        + "\n".join(parts)
        + "\n</body></html>\n"
    )


def write_html(book, info: OutputInfo, path: Path) -> Path:
    path = Path(path)
    atomic_write_text(path, book_html(book, info))
    return path
