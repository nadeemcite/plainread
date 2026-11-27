"""EPUB reader: zip + OPF + spine + nav -> Book. No third-party EPUB libs."""

from __future__ import annotations

import posixpath
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from lxml import etree
from lxml import html as lxml_html

from ..model import Block, Book, Chapter
from . import COPYRIGHT_TITLE_RE, InputError, finalize_book, new_chapter, sha256_file

NS = {
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "x": "http://www.w3.org/1999/xhtml",
    "ncx": "http://www.daisy.org/z3986/2005/ncx/",
    "epub": "http://www.idpf.org/2007/ops",
    "enc": "http://www.w3.org/2001/04/xmlenc#",
    "svg": "http://www.w3.org/2000/svg",
    "xlink": "http://www.w3.org/1999/xlink",
}
FONT_OBFUSCATION = {
    "http://www.idpf.org/2008/embedding",
    "http://ns.adobe.com/pdf/enc#RC",
}
HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
LEAF_BLOCKS = HEADINGS | {"p", "li", "figcaption", "pre", "dt", "dd", "caption"}
CONTAINERS = {
    "div",
    "section",
    "article",
    "body",
    "main",
    "header",
    "footer",
    "aside",
    "figure",
    "ul",
    "ol",
    "dl",
    "nav",
    "span",
    "center",
    "hgroup",
    "blockquote",
    "table",
    "tbody",
    "thead",
    "tfoot",
}
SKIP = {"script", "style", "head", "title", "meta", "link"}
INLINE_KEEP = {"i", "em", "b", "strong"}
BR = " "


@dataclass
class _Raw:
    kind: str
    text: str
    html: str | None
    level: int | None
    image_ref: str | None
    loc: str
    anchors: list[str]


def _local(e) -> str:
    return etree.QName(e).localname.lower() if isinstance(e.tag, str) else ""


def _classes(e) -> str:
    return (e.get("class") or "").lower()


def _text_of(e) -> str:
    """Text with <br> as newline, whitespace collapsed inside lines."""
    parts: list[str] = []

    def rec(node):
        if not isinstance(node.tag, str):
            if node.tail:
                parts.append(node.tail)
            return
        name = _local(node)
        if name in SKIP:
            if node.tail:
                parts.append(node.tail)
            return
        if name == "br":
            parts.append(BR)
        else:
            if node.text:
                parts.append(node.text)
            for c in node:
                rec(c)
        if node is not e and node.tail:
            parts.append(node.tail)

    rec(e)
    raw = "".join(parts).replace("\n", " ").replace(BR, "\n")
    lines = [" ".join(line.split()) for line in raw.split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    # collapse blank runs
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def _inline_html(e) -> str | None:
    """Simplified inner markup keeping only i/em/b/strong, if any are present."""
    if not any(_local(d) in INLINE_KEEP for d in e.iter() if d is not e):
        return None
    from html import escape

    def rec(node) -> str:
        out = escape(node.text or "") if node is not None else ""
        for c in node:
            name = _local(c)
            if name == "br":
                inner = "<br/>"
            elif name in SKIP:
                inner = ""
            elif name in INLINE_KEEP:
                tag = {"b": "strong", "i": "em"}.get(name, name)
                inner = f"<{tag}>{rec(c)}</{tag}>"
            else:
                inner = rec(c)
            out += inner + escape(c.tail or "")
        return out

    s = " ".join(rec(e).split())
    return s or None


class _EpubReader:
    def __init__(self, path: Path):
        self.path = path
        try:
            self.zf = zipfile.ZipFile(path)
        except zipfile.BadZipFile as ex:
            raise InputError(f"{path.name} is not a valid EPUB (bad zip file).") from ex
        self.names = set(self.zf.namelist())
        self.assets: dict[str, bytes] = {}

    def read_xml(self, name: str):
        if name not in self.names:
            raise InputError(f"Broken EPUB: missing {name}")
        data = self.zf.read(name)
        try:
            return etree.fromstring(data, etree.XMLParser(recover=True, resolve_entities=False))
        except etree.XMLSyntaxError as ex:
            raise InputError(f"Broken EPUB: cannot parse {name}: {ex}") from ex

    def read_xhtml(self, name: str):
        data = self.zf.read(name)
        try:
            root = etree.fromstring(
                data, etree.XMLParser(recover=True, resolve_entities=False, huge_tree=True)
            )
            if root is not None:
                return root
        except etree.XMLSyntaxError:
            pass
        return lxml_html.fromstring(data)

    def check_drm(self) -> None:
        if "META-INF/encryption.xml" not in self.names:
            return
        root = self.read_xml("META-INF/encryption.xml")
        for ed in root.iter("{%s}EncryptedData" % NS["enc"]):
            method = ed.find("enc:EncryptionMethod", NS)
            alg = method.get("Algorithm") if method is not None else ""
            if alg not in FONT_OBFUSCATION:
                raise InputError("This EPUB is DRM protected. Plainread does not remove DRM.")

    def run(self) -> Book:
        self.check_drm()
        container = self.read_xml("META-INF/container.xml")
        rootfile = container.find(".//c:rootfile", NS)
        if rootfile is None:
            raise InputError("Broken EPUB: container.xml has no rootfile")
        opf_path = rootfile.get("full-path")
        opf = self.read_xml(opf_path)
        self.opf_dir = posixpath.dirname(opf_path)

        md = opf.find("opf:metadata", NS)
        title = _first_text(md, "dc:title") or self.path.stem
        authors = [" ".join((e.text or "").split()) for e in md.findall("dc:creator", NS)]
        authors = [a for a in authors if a]
        if not authors:
            # Some EPUBs mark illustrators as creators; keep at least something.
            authors = ["Unknown"]
        language = _first_text(md, "dc:language") or "en"

        manifest: dict[str, dict] = {}
        for it in opf.find("opf:manifest", NS):
            if not isinstance(it.tag, str):
                continue
            href = unquote(it.get("href", ""))
            manifest[it.get("id")] = {
                "href": posixpath.normpath(posixpath.join(self.opf_dir, href)),
                "type": it.get("media-type", ""),
                "props": (it.get("properties") or "").split(),
            }

        cover = None
        for item in manifest.values():
            if "cover-image" in item["props"]:
                cover = item["href"]
        if cover is None:
            for m in md.findall("opf:meta", NS):
                if m.get("name") == "cover" and m.get("content") in manifest:
                    cover = manifest[m.get("content")]["href"]
        if cover and cover in self.names:
            self.assets[cover] = self.zf.read(cover)

        spine_el = opf.find("opf:spine", NS)
        spine = [
            manifest[r.get("idref")]["href"]
            for r in spine_el.findall("opf:itemref", NS)
            if r.get("idref") in manifest and r.get("linear", "yes") != "no"
        ]
        nav_href = next((i["href"] for i in manifest.values() if "nav" in i["props"]), None)
        ncx_id = spine_el.get("toc")
        ncx_href = manifest[ncx_id]["href"] if ncx_id in manifest else None
        nav_points = self.read_nav(nav_href, ncx_href)

        # Flatten spine files into raw blocks, remembering anchors.
        raws: list[tuple[str, _Raw]] = []
        for href in spine:
            if href not in self.names:
                continue
            root = self.read_xhtml(href)
            body = root.find(".//x:body", NS)
            if body is None:
                body = root.find(".//body")
            if body is None:
                continue
            ctx: set[str] = set()
            if href == nav_href:
                # The nav page itself: kept as a protected TOC, rebuilt in output.
                ctx.add("toc")
            head_title = next((e for e in root.iter() if _local(e) == "title"), None)
            first_head = next((e for e in body.iter() if _local(e) in HEADINGS), None)
            for el in (head_title, first_head):
                if el is not None and COPYRIGHT_TITLE_RE.search(" ".join(el.itertext())):
                    ctx.add("copyright")
            file_blocks: list[_Raw] = []
            self.walk(body, href, file_blocks, ctx=ctx, pending=[href])
            raws.extend((href, r) for r in file_blocks)

        chapters = self.split_chapters(raws, nav_points, spine)
        book = Book(
            title=" ".join(title.split()),
            authors=authors,
            language=language,
            cover_image=cover,
            assets=self.assets,
            chapters=chapters,
            source_format="epub",
            source_sha256=sha256_file(self.path),
        )
        return finalize_book(book)

    # ---- nav ----
    def read_nav(self, nav_href: str | None, ncx_href: str | None) -> list[tuple[str, str]]:
        """Top-level (href#frag, label) list."""
        points: list[tuple[str, str]] = []
        if nav_href and nav_href in self.names:
            root = self.read_xhtml(nav_href)
            navs = [
                n
                for n in root.iter()
                if _local(n) == "nav"
                and (n.get("{%s}type" % NS["epub"]) or n.get("type") or "") == "toc"
            ]
            if not navs:
                navs = [n for n in root.iter() if _local(n) == "nav"]
            if navs:
                ol = next((c for c in navs[0] if _local(c) in ("ol", "ul")), None)
                if ol is not None:
                    for li in ol:
                        if _local(li) != "li":
                            continue
                        a = next((c for c in li if _local(c) in ("a", "span")), None)
                        if a is None or not a.get("href"):
                            continue
                        points.append(
                            (
                                self.resolve(nav_href, a.get("href")),
                                " ".join("".join(a.itertext()).split()),
                            )
                        )
        if not points and ncx_href and ncx_href in self.names:
            root = self.read_xml(ncx_href)
            nav_map = root.find("ncx:navMap", NS)
            if nav_map is not None:
                for np_ in nav_map.findall("ncx:navPoint", NS):
                    label = " ".join("".join(np_.find("ncx:navLabel", NS).itertext()).split())
                    src = np_.find("ncx:content", NS).get("src")
                    points.append((self.resolve(ncx_href, src), label))
        return points

    def resolve(self, base_file: str, href: str) -> str:
        path, _, frag = href.partition("#")
        full = (
            posixpath.normpath(posixpath.join(posixpath.dirname(base_file), unquote(path)))
            if path
            else base_file
        )
        return f"{full}#{frag}" if frag else full

    # ---- flatten ----
    def walk(self, e, href: str, out: list[_Raw], ctx: set[str], pending: list[str]) -> None:
        for c in e:
            if not isinstance(c.tag, str):
                continue
            name = _local(c)
            if name in SKIP:
                continue
            cid = c.get("id")
            if cid:
                pending.append(f"{href}#{cid}")
            cls = _classes(c)
            sub_ctx = set(ctx)
            if "pg-boilerplate" in cls or (cid or "").startswith(("pg-header", "pg-footer")):
                sub_ctx.add("copyright")
            if "epigraph" in cls:
                sub_ctx.add("epigraph")
            if re.search(r"poem|verse|stanza|song", cls):
                sub_ctx.add("verse")
            if name == "blockquote":
                sub_ctx.add("quote")

            if name in ("img", "image") or (name == "svg" and self._svg_image(c) is not None):
                self.emit_image(c, href, out, pending)
                continue
            if name == "hr":
                out.append(_Raw("separator", "", None, None, None, href, list(pending)))
                pending.clear()
                continue
            if name == "tr":
                text = " ".join(_text_of(td) for td in c if _local(td) in ("td", "th")).strip()
                self.collect_ids(c, href, pending)
                if text:
                    out.append(self.raw_for("p", c, text, href, sub_ctx, pending))
                    pending.clear()
                continue
            if name in LEAF_BLOCKS:
                # A leaf that contains block-level children (e.g. <li><p>..</p></li>): recurse.
                if any(
                    _local(k) in LEAF_BLOCKS | {"div", "table"} for k in c if isinstance(k.tag, str)
                ):
                    self.walk(c, href, out, sub_ctx, pending)
                    continue
                for img in c.iter():
                    if img is not c and _local(img) in ("img", "image"):
                        self.emit_image(img, href, out, pending)
                text = _text_of(c)
                self.collect_ids(c, href, pending)
                if text:
                    out.append(self.raw_for(name, c, text, href, sub_ctx, pending))
                    pending.clear()
                continue
            if name in CONTAINERS or len(c):
                # Text directly in a div (no <p>) becomes a paragraph.
                has_block_child = any(
                    _local(k) in LEAF_BLOCKS | CONTAINERS | {"img", "hr", "tr", "svg", "image"}
                    for k in c
                    if isinstance(k.tag, str)
                )
                if not has_block_child and name in (
                    "div",
                    "section",
                    "center",
                    "blockquote",
                    "span",
                ):
                    text = _text_of(c)
                    self.collect_ids(c, href, pending)
                    if text:
                        out.append(self.raw_for("p", c, text, href, sub_ctx, pending))
                        pending.clear()
                    continue
                if (c.text or "").strip() and name in ("div", "section", "blockquote"):
                    out.append(
                        self.raw_for("p", c, " ".join(c.text.split()), href, sub_ctx, pending)
                    )
                    pending.clear()
                self.walk(c, href, out, sub_ctx, pending)
            # tails of block elements with text: rare, treat as paragraph
            if c.tail and c.tail.strip() and _local(e) in ("div", "body", "section"):
                out.append(
                    _Raw(
                        "paragraph", " ".join(c.tail.split()), None, None, None, href, list(pending)
                    )
                )
                pending.clear()

    def collect_ids(self, e, href: str, pending: list[str]) -> None:
        for d in e.iter():
            if d is not e and isinstance(d.tag, str) and d.get("id"):
                pending.append(f"{href}#{d.get('id')}")

    def raw_for(
        self, name: str, e, text: str, href: str, ctx: set[str], pending: list[str]
    ) -> _Raw:
        cls = _classes(e)
        level = None
        if "toc" in ctx:
            kind = "toc"
        elif "copyright" in ctx:
            kind = "copyright"
        elif name in HEADINGS:
            kind, level = "heading", int(name[1])
        elif name == "li":
            kind = "list_item"
        elif name in ("figcaption", "caption") or "caption" in cls:
            kind = "caption"
        elif "epigraph" in ctx or "epigraph" in cls:
            kind = "epigraph"
        elif "verse" in ctx or re.search(r"poem|verse|stanza", cls):
            kind = "verse"
        elif "quote" in ctx:
            kind = "quote"
        elif re.fullmatch(r"[\s*#·•~⁂—-]{1,20}", text) and re.search(r"[*#·•⁂~]", text):
            kind = "separator"
        else:
            kind = "paragraph"
        loc = href + (f"#{e.get('id')}" if e.get("id") else "")
        return _Raw(kind, text, _inline_html(e), level, None, loc, list(pending))

    def _svg_image(self, svg):
        for d in svg.iter():
            if _local(d) == "image":
                return d
        return None

    def emit_image(self, e, href: str, out: list[_Raw], pending: list[str]) -> None:
        if _local(e) == "svg":
            e = self._svg_image(e)
        src = e.get("src") or e.get("{%s}href" % NS["xlink"]) or e.get("href")
        if not src or src.startswith(("http:", "https:", "data:")):
            return
        ref = self.resolve(href, src).split("#")[0]
        if ref not in self.names:
            return
        self.assets.setdefault(ref, self.zf.read(ref))
        alt = " ".join((e.get("alt") or "").split())
        out.append(_Raw("image", alt, None, None, ref, href, list(pending)))
        pending.clear()

    # ---- chapters ----
    def split_chapters(self, raws, nav_points, spine) -> list[Chapter]:
        # index of the first block at or after each anchor
        anchor_at: dict[str, int] = {}
        for i, (_href, r) in enumerate(raws):
            for a in r.anchors:
                anchor_at.setdefault(a, i)
        starts: list[tuple[int, str]] = []
        for target, label in nav_points:
            idx = anchor_at.get(target)
            if idx is None and "#" not in target:
                idx = anchor_at.get(target)
            if idx is None:
                continue
            starts.append((idx, label))
        starts = sorted({i: lbl for i, lbl in reversed(starts)}.items())

        if not starts:
            # No usable nav: one chapter per spine file.
            chapters: list[Chapter] = []
            cur_href = None
            for href, r in raws:
                if href != cur_href:
                    chapters.append(new_chapter(posixpath.basename(href)))
                    cur_href = href
                chapters[-1].blocks.append(_to_block(r))
            for ch in chapters:
                head = next((b for b in ch.blocks if b.kind == "heading"), None)
                if head:
                    ch.title = head.text.replace("\n", " ")
            return _merge_empty(chapters)

        chapters = []
        if starts[0][0] > 0:
            pre = raws[: starts[0][0]]
            head = next((r for _, r in pre if r.kind == "heading"), None)
            chapters.append(new_chapter(head.text if head else "Front matter"))
            chapters[-1].blocks = [_to_block(r) for _, r in pre]
        for n, (idx, label) in enumerate(starts):
            end = starts[n + 1][0] if n + 1 < len(starts) else len(raws)
            # A new spine file of boilerplate after the last nav point becomes its own chapter.
            ch = new_chapter(_short_title(label))
            ch.blocks = [_to_block(r) for _, r in raws[idx:end]]
            chapters.append(ch)

        # Mark cover pages.
        return _merge_empty(chapters)


def _short_title(label: str) -> str:
    label = " ".join(label.split())
    if len(label) > 80:
        cut = label[:80].rsplit(" ", 1)[0]
        return cut + "…"
    return label


def _to_block(r: _Raw) -> Block:
    return Block(
        id="",
        kind=r.kind,
        text=r.text,
        html=r.html,
        level=r.level,
        image_ref=r.image_ref,
        source_loc=r.loc,
    )


TEXT_KINDS = {"paragraph", "quote", "epigraph", "verse", "list_item", "copyright", "toc"}


def _merge_empty(chapters: list[Chapter]) -> list[Chapter]:
    """Chapters with no body text (only headings/images/rules) join the next chapter."""
    out: list[Chapter] = []
    carry: Chapter | None = None
    for ch in chapters:
        has_text = any(b.kind in TEXT_KINDS for b in ch.blocks)
        if carry is not None:
            carry.blocks.extend(ch.blocks)
            ch = carry
            has_text = any(b.kind in TEXT_KINDS for b in ch.blocks)
            carry = None
        if not has_text:
            carry = ch
            continue
        out.append(ch)
    if carry is not None:
        if out and not any(b.kind == "cover" for b in carry.blocks):
            out[-1].blocks.extend(carry.blocks)
        else:
            out.append(carry)
    return out


def _first_text(md, path: str) -> str | None:
    e = md.find(path, NS)
    return (e.text or "").strip() if e is not None and e.text else None


def read_epub(path: Path) -> Book:
    reader = _EpubReader(path)
    book = reader.run()
    _mark_cover(book)
    return finalize_book(book)


def _mark_cover(book: Book) -> None:
    """The cover image block (and its chapter, if it has no text) is the cover page."""
    if not book.cover_image:
        return
    cover_bytes = book.assets.get(book.cover_image)
    for ch in book.chapters[:2]:
        for b in ch.blocks:
            if b.kind == "image" and (
                b.image_ref == book.cover_image
                or (cover_bytes is not None and book.assets.get(b.image_ref) == cover_bytes)
            ):
                b.kind = "cover"
                return
