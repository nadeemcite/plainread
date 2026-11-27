"""PDF reader: pdfplumber lines with positions -> Book.

Lines inside paragraphs are kept joined with "\n"; cleanup/normalize.py repairs
hyphenation and joins the wraps, because it can count word forms across the book.
Lines alone in the header/footer zone become their own blocks with a
"page N (header|footer)" location, so cleanup can judge them.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from ..model import Block, Book, Chapter
from . import MAIN_CHAPTER_RE, InputError, finalize_book, new_chapter, sha256_file

ZONE = 0.10  # top/bottom fraction of the page
SENT_END = re.compile(r"[.?!\"”’)\]]$")
TOC_LINE = re.compile(r"(\.\s?){3,}\s*\d+\s*$|\s\d{1,4}\s*$")
ROMAN = re.compile(r"^[ivxlcdm]+\.?$", re.I)
# A line with a URL or domain is never treated as a heading (headings are protected).
URLISH = re.compile(r"https?://|www\.|\b[\w-]+\.(com|net|org|io|info|ru|me|club)\b", re.I)


@dataclass
class Line:
    page: int
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float
    font: str
    zone: str = "body"  # body | header | footer


@dataclass
class PageInfo:
    index: int
    width: float
    height: float
    lines: list[Line] = field(default_factory=list)
    images: list[dict] = field(default_factory=list)
    words: int = 0


def _group_lines(words: list[dict], page: int) -> list[Line]:
    words = sorted(words, key=lambda w: (round(w["top"]), w["x0"]))
    lines: list[list[dict]] = []
    for w in words:
        if lines:
            last = lines[-1]
            tol = max(2.0, 0.4 * w["size"])
            if abs(last[0]["top"] - w["top"]) <= tol:
                last.append(w)
                continue
        lines.append([w])
    out = []
    for ws in lines:
        ws.sort(key=lambda w: w["x0"])
        sizes = Counter(round(w["size"], 1) for w in ws)
        fonts = Counter(w.get("fontname", "") for w in ws)
        out.append(
            Line(
                page=page,
                text=" ".join(w["text"] for w in ws),
                x0=min(w["x0"] for w in ws),
                x1=max(w["x1"] for w in ws),
                top=min(w["top"] for w in ws),
                bottom=max(w["bottom"] for w in ws),
                size=sizes.most_common(1)[0][0],
                font=fonts.most_common(1)[0][0],
            )
        )
    return out


def _load_pages(path: Path) -> list[PageInfo]:
    import pdfplumber

    pages: list[PageInfo] = []
    try:
        pdf = pdfplumber.open(str(path))
    except Exception as ex:  # pdfminer raises many types
        raise InputError(f"Cannot open {path.name} as a PDF: {ex}") from ex
    with pdf:
        if getattr(pdf.doc, "encryption", None) and not pdf.pages:
            raise InputError("This PDF is encrypted. Plainread does not remove DRM.")
        for i, pg in enumerate(pdf.pages):
            # Justified text often has no space glyphs and word gaps under 3pt, so the
            # default x_tolerance fuses words. A size-relative tolerance keeps them apart.
            words = pg.extract_words(
                extra_attrs=["size", "fontname"], keep_blank_chars=False, x_tolerance_ratio=0.15
            )
            info = PageInfo(i, float(pg.width), float(pg.height), words=len(words))
            info.lines = _group_lines(words, i)
            info.images = [
                {
                    "x0": im["x0"],
                    "top": im["top"],
                    "w": im["x1"] - im["x0"],
                    "h": im["bottom"] - im["top"],
                    "srcsize": im.get("srcsize", (0, 0)),
                }
                for im in pg.images
            ]
            pages.append(info)
    return pages


def _extract_images(path: Path) -> dict[int, list[tuple[str, bytes, tuple[int, int]]]]:
    """page index -> [(name, bytes, (w,h))] via pypdf."""
    from pypdf import PdfReader

    out: dict[int, list] = {}
    try:
        reader = PdfReader(str(path))
        for i, page in enumerate(reader.pages):
            imgs = []
            try:
                for im in page.images:
                    try:
                        w, h = im.image.size if im.image is not None else (0, 0)
                    except Exception:
                        w, h = 0, 0
                    name = im.name
                    ext = Path(name).suffix.lower() or ".png"
                    data = im.data
                    if ext not in (".jpg", ".jpeg", ".png", ".gif") and im.image is not None:
                        import io

                        buf = io.BytesIO()
                        im.image.save(buf, format="PNG")
                        data, ext = buf.getvalue(), ".png"
                    imgs.append((f"images/p{i + 1:04d}-{len(imgs) + 1}{ext}", data, (w, h)))
            except Exception:
                pass
            out[i] = imgs
    except Exception:
        return {}
    return out


def _outline(path: Path) -> list[tuple[str, int]]:
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
        result: list[tuple[str, int]] = []

        def walk(items, depth):
            for it in items:
                if isinstance(it, list):
                    if depth == 0:
                        walk(it, depth + 1)
                    continue
                try:
                    result.append((str(it.title), reader.get_destination_page_number(it)))
                except Exception:
                    pass

        walk(reader.outline, 0)
        return result
    except Exception:
        return []


def _mode(values: list[float]) -> float:
    return Counter(values).most_common(1)[0][0] if values else 0.0


def read_pdf(path: Path) -> Book:
    pages = _load_pages(path)
    if not pages:
        raise InputError(f"{path.name} has no pages.")
    with_text = sum(1 for p in pages if p.words >= 3)
    if with_text / len(pages) < 0.2:
        raise InputError(
            f"{path.name} looks like a scanned PDF with no text layer. Run OCR first, "
            "for example: ocrmypdf input.pdf output.pdf"
        )

    all_lines = [ln for p in pages for ln in p.lines]
    body_size = _mode([ln.size for ln in all_lines for _ in range(max(1, len(ln.text) // 10))])
    reader_log: list[dict] = []

    # Zones: a line alone at the top/bottom with a gap from the body.
    for p in pages:
        _mark_zones(p, body_size)

    # Body geometry.
    body_lines = [ln for ln in all_lines if ln.zone == "body" and abs(ln.size - body_size) < 0.6]
    left = _mode([round(ln.x0) for ln in body_lines]) if body_lines else 0
    right = (
        statistics.quantiles([ln.x1 for ln in body_lines], n=10)[-1]
        if len(body_lines) > 10
        else (max((ln.x1 for ln in body_lines), default=0))
    )
    gaps = []
    for p in pages:
        bl = [ln for ln in p.lines if ln.zone == "body"]
        for a, b in zip(bl, bl[1:]):
            if abs(a.size - body_size) < 0.6 and abs(b.size - body_size) < 0.6:
                gaps.append(round(b.top - a.top, 1))
    line_step = _mode(gaps) if gaps else body_size * 1.3

    images = _extract_images(path)
    assets: dict[str, bytes] = {}
    cover_ref: str | None = None

    blocks: list[tuple[int, Block]] = []  # (page, block)
    pending_zone: list[tuple[int, Block]] = []
    para: list[Line] = []
    para_page = 0

    def flush_para():
        nonlocal para
        if para:
            text = "\n".join(ln.text for ln in para)
            loc = f"page {para[0].page + 1}"
            blocks.append((para[0].page, Block("", "paragraph", text, source_loc=loc)))
            para = []
        for item in pending_zone:
            blocks.append(item)
        pending_zone.clear()

    for p in pages:
        pnum = p.index + 1
        # Images on the page.
        page_imgs = images.get(p.index, [])
        big = []
        for name, data, (w, h) in page_imgs:
            if w and h and (w < 50 or h < 50):
                reader_log.append(
                    {"rule": "tiny_image", "location": f"page {pnum}", "text": f"{name} {w}x{h}"}
                )
                continue
            big.append((name, data, w * h))
        if p.index == 0 and big and p.words < 30:
            name, data, _ = max(big, key=lambda t: t[2])
            cover_ref = name
            assets[name] = data
            flush_para()
            blocks.append((p.index, Block("", "cover", "", image_ref=name, source_loc="page 1")))
            big = [b for b in big if b[0] != name]

        # Printed TOC page.
        body = [ln for ln in p.lines if ln.zone == "body"]
        if _looks_like_toc(body):
            flush_para()
            blocks.append(
                (
                    p.index,
                    Block("", "toc", "\n".join(ln.text for ln in body), source_loc=f"page {pnum}"),
                )
            )
            for ln in p.lines:
                if ln.zone != "body":
                    blocks.append((p.index, _zone_block(ln)))
            continue

        page_img_blocks = []
        for name, data, _ in big:
            assets[name] = data
            page_img_blocks.append(
                (p.index, Block("", "image", "", image_ref=name, source_loc=f"page {pnum}"))
            )

        first_body = True
        prev: Line | None = para[-1] if para else None
        for ln in p.lines:
            if ln.zone != "body":
                blk = _zone_block(ln)
                if para:
                    pending_zone.append((p.index, blk))
                else:
                    blocks.append((p.index, blk))
                continue
            is_heading = (
                ln.size >= body_size * 1.15 and len(ln.text) < 120 and not URLISH.search(ln.text)
            )
            if is_heading:
                flush_para()
                blocks.append(
                    (
                        p.index,
                        Block(
                            "",
                            "heading",
                            ln.text,
                            level=_heading_level(ln.size, body_size),
                            source_loc=f"page {pnum}",
                        ),
                    )
                )
                prev = None
                first_body = False
                continue
            new_para = False
            if prev is None:
                new_para = True
            elif first_body:
                # Page break: keep the paragraph going unless the sentence ended and
                # the new line is indented or the last line was short.
                ended = bool(SENT_END.search(prev.text))
                indented = ln.x0 > left + 0.8 * body_size
                short = prev.x1 < right - 0.12 * (right - left)
                new_para = ended and (indented or short)
            else:
                gap = ln.top - prev.top
                indented = ln.x0 > left + 0.8 * body_size
                short = prev.x1 < right - 0.12 * (right - left)
                ended = bool(SENT_END.search(prev.text))
                if gap > line_step * 1.45 or (indented and not _hanging(prev, left, body_size)):
                    new_para = True
                elif short and ended:
                    new_para = True
                elif abs(ln.size - prev.size) > 0.6:
                    new_para = True
            if new_para:
                flush_para()
                para_page = p.index
            para.append(ln)
            prev = ln
            first_body = False
        # Images go after text that was finished before them on the page.
        if page_img_blocks:
            if para:
                pending_zone.extend(page_img_blocks)
            else:
                blocks.extend(page_img_blocks)
    flush_para()
    del para_page

    chapters = _split_chapters(blocks, pages, path)
    meta_title, meta_author = _metadata(path)
    title = meta_title or _guess_title(blocks) or path.stem
    book = Book(
        title=title,
        authors=[meta_author] if meta_author else ["Unknown"],
        language="en",
        cover_image=cover_ref,
        assets=assets,
        chapters=chapters,
        source_format="pdf",
        source_sha256=sha256_file(path),
        reader_log=reader_log,
    )
    return finalize_book(book)


def _hanging(prev: Line, left: float, body_size: float) -> bool:
    return prev.x0 > left + 0.8 * body_size and False


def _zone_block(ln: Line) -> Block:
    return Block("", "paragraph", ln.text, source_loc=f"page {ln.page + 1} ({ln.zone})")


def _heading_level(size: float, body: float) -> int:
    r = size / body if body else 1
    if r >= 1.8:
        return 1
    if r >= 1.4:
        return 2
    return 3


def _mark_zones(p: PageInfo, body_size: float) -> None:
    if not p.lines:
        return
    top_limit = p.height * ZONE
    bottom_limit = p.height * (1 - ZONE)
    lines = sorted(p.lines, key=lambda ln: ln.top)
    # From the top: lines in the zone that sit apart from the next line.
    for i, ln in enumerate(lines):
        if ln.top > top_limit:
            break
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        gap = (nxt.top - ln.bottom) if nxt else 999
        if gap > body_size * 0.9 or abs(ln.size - body_size) > 0.6:
            ln.zone = "header"
        else:
            break
    for i in range(len(lines) - 1, -1, -1):
        ln = lines[i]
        if ln.bottom < bottom_limit:
            break
        prv = lines[i - 1] if i > 0 else None
        gap = (ln.top - prv.bottom) if prv else 999
        if gap > body_size * 0.9 or abs(ln.size - body_size) > 0.6:
            ln.zone = "footer"
        else:
            break
    p.lines = lines


def _looks_like_toc(body: list[Line]) -> bool:
    if len(body) < 2:
        return False
    leader = sum(1 for ln in body if re.search(r"(\.\s?){4,}", ln.text))
    ends_num = sum(1 for ln in body if TOC_LINE.search(ln.text))
    has_contents = any(re.match(r"^\s*(table of )?contents\b", ln.text, re.I) for ln in body)
    return leader >= 2 or (ends_num >= max(3, 0.6 * len(body))) or (has_contents and ends_num >= 2)


def _split_chapters(
    blocks: list[tuple[int, Block]], pages: list[PageInfo], path: Path
) -> list[Chapter]:
    outline = _outline(path)
    starts: list[tuple[int, str]] = []  # (block index, title)
    if outline:
        for title, page in outline:
            idx = next((i for i, (pg, _b) in enumerate(blocks) if pg >= page), None)
            if idx is None:
                continue
            # Prefer the heading on that page matching the title.
            for j in range(idx, len(blocks)):
                pg, b = blocks[j]
                if pg != page:
                    break
                if b.kind == "heading" and _similar(b.text, title):
                    idx = j
                    break
            starts.append((idx, title.strip()))
    if not starts:
        for i, (pg, b) in enumerate(blocks):
            if b.kind != "heading":
                continue
            prev_heading = i > 0 and blocks[i - 1][1].kind == "heading" and blocks[i - 1][0] == pg
            if MAIN_CHAPTER_RE.search(b.text) or (b.level == 1 and not prev_heading):
                starts.append((i, b.text))
    if not starts:
        # Fallback: a "Part" every ~10 pages.
        last_pg = -1
        n = 0
        for i, (pg, _b) in enumerate(blocks):
            if pg // 10 != last_pg:
                last_pg = pg // 10
                n += 1
                starts.append((i, f"Part {n}"))
    starts = sorted(dict(sorted(starts, reverse=True)).items())
    chapters: list[Chapter] = []
    if starts and starts[0][0] > 0:
        ch = new_chapter("Front matter")
        ch.blocks = [b for _, b in blocks[: starts[0][0]]]
        chapters.append(ch)
    for n, (idx, title) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(blocks)
        ch = new_chapter(" ".join(title.split()))
        ch.blocks = [b for _, b in blocks[idx:end]]
        chapters.append(ch)
    return chapters


def _similar(a: str, b: str) -> bool:
    na = re.sub(r"\W+", "", a.lower())
    nb = re.sub(r"\W+", "", b.lower())
    return bool(na) and (na in nb or nb in na)


def _metadata(path: Path) -> tuple[str | None, str | None]:
    from pypdf import PdfReader

    try:
        meta = PdfReader(str(path)).metadata or {}
        title = (meta.get("/Title") or "").strip() or None
        author = (meta.get("/Author") or "").strip() or None
        return title, author
    except Exception:
        return None, None


def _guess_title(blocks) -> str | None:
    for _pg, b in blocks[:20]:
        if b.kind == "heading" and b.level == 1:
            return b.text
    return None
