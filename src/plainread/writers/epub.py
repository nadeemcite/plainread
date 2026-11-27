"""EPUB 3 writer with nav.xhtml and toc.ncx. Images copied byte for byte."""

from __future__ import annotations

import hashlib
import uuid
import zipfile
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from . import (
    NOT_SIMPLIFIED,
    OutputInfo,
    asset_names,
    media_type,
    output_title,
    split_verse_note,
    toc_entries,
)

CSS = """
body { font-family: serif; line-height: 1.5; margin: 0 4%; }
h1, h2, h3, h4 { line-height: 1.2; }
p { margin: 0 0 0.8em 0; text-indent: 0; }
.original-title { font-size: 0.8em; color: #666; margin-top: -0.5em; }
.title-page { text-align: center; }
.epigraph { margin: 1em 2em; font-style: italic; }
.verse { margin: 1em 2em; }
.simple-note { font-size: 0.9em; color: #444; border-left: 3px solid #bbb; padding-left: 0.6em; }
.caption { font-size: 0.9em; text-align: center; color: #444; }
.copyright { font-size: 0.85em; }
.notice { font-size: 0.95em; border: 1px solid #bbb; padding: 0.8em; }
.not-simplified { font-size: 0.75em; color: #a00; }
figure { margin: 1em 0; text-align: center; }
figure img, .cover img { max-width: 100%; }
.cover { text-align: center; }
.separator { text-align: center; }
.contents li { margin-bottom: 0.4em; }
.contents .orig { font-size: 0.8em; color: #666; }
"""


def _xhtml(title: str, body: str, lang: str, extra_ns: str = "") -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"{extra_ns} '
        f'xml:lang="{lang}" lang="{lang}">\n<head><meta charset="utf-8"/>'
        f"<title>{escape(title)}</title>"
        '<link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
        f"<body>\n{body}\n</body>\n</html>\n"
    )


def _text_html(text: str) -> str:
    t = text
    marker = ""
    if t.startswith(NOT_SIMPLIFIED):
        t = t[len(NOT_SIMPLIFIED) :].lstrip()
        marker = f'<span class="not-simplified">{NOT_SIMPLIFIED}</span> '
    return marker + "<br/>".join(escape(line) for line in t.split("\n"))


def _block_html(b, img_map: dict[str, str], use_html: bool) -> str:
    inner = b.html if (use_html and b.html and not b.rewrite) else _text_html(b.text)
    k = b.kind
    if k == "heading":
        lvl = min(max(b.level or 2, 1), 6)
        return f"<h{lvl}>{inner}</h{lvl}>"
    if k == "title_page":
        lvl = min(max(b.level or 1, 1), 6)
        return f'<h{lvl} class="title-page">{inner}</h{lvl}>'
    if k in ("image", "cover"):
        if not b.image_ref or b.image_ref not in img_map:
            return ""
        alt = escape(b.text or "")
        cls = ' class="cover"' if k == "cover" else ""
        return f'<figure{cls}><img src="{img_map[b.image_ref]}" alt="{alt}"/></figure>'
    if k == "separator":
        return (
            '<hr class="separator"/>' if not b.text.strip() else f'<p class="separator">{inner}</p>'
        )
    if k == "caption":
        return f'<p class="caption">{inner}</p>'
    if k == "copyright":
        return f'<p class="copyright">{inner}</p>'
    if k == "epigraph":
        return f'<div class="epigraph"><p>{inner}</p></div>'
    if k == "quote":
        return f"<blockquote><p>{inner}</p></blockquote>"
    if k == "verse":
        verse, note = split_verse_note(b.text)
        html = f'<div class="verse"><p>{_text_html(verse)}</p></div>'
        if note:
            html += f'<p class="simple-note"><em>In simple words:</em> {escape(note)}</p>'
        return html
    if k == "list_item":
        return f"<li>{inner}</li>"
    return f"<p>{inner}</p>"


def chapter_body(
    ch, img_map: dict[str, str], contents_html: str | None, use_html: bool
) -> tuple[str, bool]:
    """Returns (body html, used_contents)."""
    parts: list[str] = []
    in_list = False
    used_contents = False
    title_done = False
    for b in ch.blocks:
        if b.kind == "toc":
            if contents_html:
                # The book's own contents list is rebuilt from the real chapters.
                if not used_contents:
                    parts.append(contents_html)
                    used_contents = True
                continue
            # Other lists (e.g. list of illustrations) are copied as they are.
            parts.append(f'<p class="toc-line">{_text_html(b.text)}</p>')
            continue
        if b.kind == "list_item" and not in_list:
            parts.append("<ul>")
            in_list = True
        elif b.kind != "list_item" and in_list:
            parts.append("</ul>")
            in_list = False
        html = _block_html(b, img_map, use_html)
        if html:
            parts.append(html)
        if (
            b.kind == "heading"
            and not title_done
            and ch.original_title
            and b.text.strip() == ch.title.strip()
            and ch.original_title.strip() != ch.title.strip()
        ):
            parts.append(f'<p class="original-title">{escape(ch.original_title)}</p>')
            title_done = True
    if in_list:
        parts.append("</ul>")
    return "\n".join(parts), used_contents


def contents_page_html(book, heading: str = "Contents") -> str:
    items = []
    for cid, title, orig in toc_entries(book):
        o = f'<br/><span class="orig">{escape(orig)}</span>' if orig else ""
        items.append(f'<li><a href="{cid}.xhtml">{escape(title)}</a>{o}</li>')
    return f'<div class="contents"><h2>{escape(heading)}</h2><ol>{"".join(items)}</ol></div>'


def write_epub(book, info: OutputInfo, path: Path, use_html: bool = True) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lang = info.language_code or book.language or "en"
    title = output_title(book.title, info)
    img_map = asset_names(book.assets)
    ident = "urn:uuid:" + str(
        uuid.UUID(hashlib.sha256((book.source_sha256 + title).encode()).hexdigest()[:32])
    )
    modified = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    has_toc_block = any(b.kind == "toc" for b in book.all_blocks())
    contents_html = contents_page_html(book) if has_toc_block else None

    # Spine documents: (id, href, title, body, in_nav)
    docs: list[tuple[str, str, str, str, bool]] = []
    if book.cover_image and book.cover_image in img_map:
        docs.append(
            (
                "cover",
                "cover.xhtml",
                "Cover",
                f'<div class="cover"><img src="{img_map[book.cover_image]}" alt="Cover"/></div>',
                False,
            )
        )
    notice_doc = None
    if info.notice:
        paras = "".join(f"<p>{escape(p)}</p>" for p in info.notice.split("\n\n") if p.strip())
        notice_doc = (
            "notice",
            "notice.xhtml",
            "About this version",
            f'<div class="notice">{paras}</div>',
            False,
        )
    title_page_chapter = next(
        (i for i, ch in enumerate(book.chapters) if any(b.kind == "title_page" for b in ch.blocks)),
        None,
    )
    if notice_doc and title_page_chapter is None:
        docs.append(notice_doc)
    used_contents = False
    for i, ch in enumerate(book.chapters):
        blocks_wo_cover = [
            b for b in ch.blocks if not (b.kind == "cover" and b.image_ref == book.cover_image)
        ]
        ch_view = type(ch)(
            ch.id,
            ch.title,
            blocks_wo_cover,
            ch.is_front_matter,
            ch.is_back_matter,
            ch.original_title,
        )
        body, used = chapter_body(
            ch_view, img_map, None if used_contents else contents_html, use_html
        )
        used_contents = used_contents or used
        if body.strip():
            docs.append((ch.id, f"{ch.id}.xhtml", ch.title, body, True))
        else:
            docs.append((ch.id, f"{ch.id}.xhtml", ch.title, f"<h2>{escape(ch.title)}</h2>", True))
        if notice_doc and title_page_chapter == i:
            docs.append(notice_doc)

    nav_items = "".join(
        f'<li><a href="{href}">{escape(t)}</a></li>'
        for (_id, href, t, _b, in_nav) in docs
        if in_nav
    )
    nav = _xhtml(
        "Contents",
        f'<nav epub:type="toc" id="toc"><h1>Contents</h1><ol>{nav_items}</ol></nav>',
        lang,
    )
    nav_points = "".join(
        f'<navPoint id="np{n}" playOrder="{n}"><navLabel><text>{escape(t)}</text></navLabel>'
        f'<content src="{href}"/></navPoint>'
        for n, (_id, href, t, _b, _in) in enumerate([d for d in docs if d[4]], 1)
    )
    ncx = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        f'<head><meta name="dtb:uid" content="{ident}"/></head>'
        f"<docTitle><text>{escape(title)}</text></docTitle><navMap>{nav_points}</navMap></ncx>"
    )

    manifest = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="style.css" media-type="text/css"/>',
    ]
    for n, (src, dst) in enumerate(img_map.items(), 1):
        props = ' properties="cover-image"' if src == book.cover_image else ""
        iid = "cover-image" if src == book.cover_image else f"img{n}"
        manifest.append(f'<item id="{iid}" href="{dst}" media-type="{media_type(dst)}"{props}/>')
    for did, href, _t, _b, _in in docs:
        manifest.append(f'<item id="x-{did}" href="{href}" media-type="application/xhtml+xml"/>')
    spine = "".join(f'<itemref idref="x-{did}"/>' for did, *_ in docs)
    creators = "".join(f"<dc:creator>{escape(a)}</dc:creator>" for a in book.authors)
    cover_meta = '<meta name="cover" content="cover-image"/>' if book.cover_image in img_map else ""
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="bookid">{ident}</dc:identifier>'
        f"<dc:title>{escape(title)}</dc:title>{creators}"
        f"<dc:language>{escape(lang)}</dc:language>"
        f'<meta property="dcterms:modified">{modified}</meta>'
        "<dc:contributor>Plainread</dc:contributor>"
        f"{cover_meta}</metadata>"
        f"<manifest>{''.join(manifest)}</manifest>"
        f'<spine toc="ncx">{spine}</spine></package>'
    )
    container = (
        '<?xml version="1.0"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
        "</rootfiles></container>"
    )

    tmp = path.with_name(path.name + ".tmp")
    with zipfile.ZipFile(tmp, "w") as z:
        z.writestr(
            zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED
        )

        def put(name, data):
            z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)

        put("META-INF/container.xml", container)
        put("OEBPS/content.opf", opf)
        put("OEBPS/nav.xhtml", nav)
        put("OEBPS/toc.ncx", ncx)
        put("OEBPS/style.css", CSS)
        for src, dst in img_map.items():
            put(f"OEBPS/{dst}", book.assets[src])
        for _did, href, t, body, _in in docs:
            put(f"OEBPS/{href}", _xhtml(t, body, lang))
    tmp.replace(path)
    return path
