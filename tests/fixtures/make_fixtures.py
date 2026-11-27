"""Generate synthetic test fixtures from public-domain text.

Run: python tests/fixtures/make_fixtures.py
Creates junk.pdf, scanned.pdf, junk.epub, drm.epub next to this file.
Output is deterministic so golden files stay stable.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

HERE = Path(__file__).parent
EXCERPT = HERE / "stave_excerpt.txt"

INLINE_WATERMARK = "OceanofPDF.com"
URL_SENTENCE = (
    "A copy of the old map of the street is still kept at www.example.org/maps, "
    "and anyone may look at it."
)


def load_excerpt() -> list[tuple[str, list[str]]]:
    chapters: list[tuple[str, list[str]]] = []
    for line in EXCERPT.read_text(encoding="utf-8").splitlines():
        if line.startswith("# ") or not line.strip():
            continue
        if line.startswith("## "):
            chapters.append((line[3:].strip(), []))
        else:
            chapters[-1][1].append(line.strip())
    return chapters


# ---------------------------------------------------------------- PDF ----


def _cover_png() -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (400, 600), (120, 20, 30))
    d = ImageDraw.Draw(img)
    d.rectangle((30, 30, 370, 570), outline=(240, 220, 160), width=6)
    d.ellipse((120, 200, 280, 360), fill=(240, 220, 160))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _wrap(text: str, font: str, size: float, width: float, hyphenate_every: int = 7):
    """Simple greedy wrap. Every Nth long overflowing word is hyphenated, like a typesetter."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    lines: list[str] = []
    cur = ""
    count = 0
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if stringWidth(trial, font, size) <= width:
            cur = trial
            continue
        core = word.rstrip('.,;:!?”’"')
        if len(core) >= 8 and core.isalpha() and core.islower():
            count += 1
            if count % hyphenate_every == 1:
                for cut in range(len(core) - 3, 3, -1):
                    head = f"{cur} {word[:cut]}-".strip()
                    if stringWidth(head, font, size) <= width:
                        lines.append(head)
                        cur = word[cut:]
                        break
                else:
                    lines.append(cur)
                    cur = word
                continue
        lines.append(cur)
        cur = word
    if cur:
        lines.append(cur)
    return lines


def make_junk_pdf(path: Path) -> None:
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    W, H = A5
    margin_x, top, bottom = 50, H - 60, 60
    body_font, body_size, lead = "Times-Roman", 10.5, 13.5
    c = canvas.Canvas(str(path), pagesize=A5, invariant=1)
    c.setTitle("A Christmas Carol")
    c.setAuthor("Charles Dickens")

    # Page 1: cover (image only).
    c.drawImage(ImageReader(io.BytesIO(_cover_png())), 60, 80, width=W - 120, height=H - 160)
    c.showPage()

    # Page 2: copyright / title page.
    c.setFont("Times-Bold", 20)
    c.drawCentredString(W / 2, H - 150, "A CHRISTMAS CAROL")
    c.setFont("Times-Roman", 13)
    c.drawCentredString(W / 2, H - 180, "Charles Dickens")
    c.setFont("Times-Roman", 9)
    c.drawCentredString(W / 2, 120, "This text is in the public domain.")
    c.showPage()

    # Page 3: printed TOC with leader dots.
    c.setFont("Times-Bold", 14)
    c.drawString(margin_x, H - 100, "CONTENTS")
    c.setFont("Times-Roman", body_size)
    y = H - 140
    for name, pg in (
        ("Stave One. Marley’s Ghost", "4"),
        ("Stave Two. The First of the Three Spirits", "8"),
    ):
        c.drawString(margin_x, y, name)
        c.drawRightString(W - margin_x, y, pg)
        from reportlab.pdfbase.pdfmetrics import stringWidth

        x = margin_x + stringWidth(name, "Times-Roman", body_size) + 4
        dots = ""
        while stringWidth(dots + " .", "Times-Roman", body_size) < (W - margin_x - 12) - x:
            dots += " ."
        c.drawString(x, y, dots)
        y -= 22
    c.showPage()

    page_no = [4]

    def furniture():
        c.setFont("Times-Italic", 8.5)
        c.drawCentredString(W / 2, H - 32, "A CHRISTMAS CAROL")
        c.setFont("Times-Roman", 9)
        c.drawCentredString(W / 2, 40, str(page_no[0]))
        c.setFont("Helvetica", 7)
        c.drawRightString(W - 20, 22, "OceanofPDF.com")

    def new_page():
        c.showPage()
        page_no[0] += 1

    chapters = load_excerpt()
    first_para_done = False
    for ci, (title, paras) in enumerate(chapters):
        furniture()
        y = top - 40
        c.setFont("Times-Bold", 17)
        c.drawCentredString(W / 2, y, title)
        y -= 26
        sub = "MARLEY’S GHOST." if ci == 0 else "THE FIRST OF THE THREE SPIRITS."
        c.setFont("Times-Bold", 12.5)
        c.drawCentredString(W / 2, y, sub)
        y -= 30
        for pi, para in enumerate(paras):
            if ci == 0 and pi == 3:
                para = para + " " + URL_SENTENCE
            if ci == 0 and pi == 5 and not first_para_done:
                words = para.split()
                words.insert(12, INLINE_WATERMARK)
                para = " ".join(words)
                first_para_done = True
            lines = _wrap(para, body_font, body_size, W - 2 * margin_x - 0)
            for li, line in enumerate(lines):
                if y < bottom:
                    new_page()
                    furniture()
                    y = top
                indent = 14 if li == 0 else 0
                c.setFont(body_font, body_size)
                if li == len(lines) - 1 or li == 0:
                    c.drawString(margin_x + indent, y, line)
                else:
                    # justified
                    from reportlab.pdfbase.pdfmetrics import stringWidth

                    words = line.split(" ")
                    if len(words) > 1:
                        total = sum(stringWidth(w, body_font, body_size) for w in words)
                        gap = (W - 2 * margin_x - total) / (len(words) - 1)
                        x = margin_x
                        for w in words:
                            c.drawString(x, y, w)
                            x += stringWidth(w, body_font, body_size) + gap
                    else:
                        c.drawString(margin_x, y, line)
                y -= lead
            y -= 3
        new_page()
        if ci == 0:
            # Injected promo page between chapters.
            c.setFont("Helvetica-Bold", 14)
            c.drawCentredString(
                W / 2, H / 2 + 20, "Download more free books at www.example-ebooks.com"
            )
            c.setFont("Helvetica", 10)
            c.drawCentredString(W / 2, H / 2 - 5, "Join our Telegram channel for daily ebooks")
            new_page()
    c.save()


def make_scanned_pdf(path: Path) -> None:
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    W, H = A5
    c = canvas.Canvas(str(path), pagesize=A5, invariant=1)
    for _ in range(3):
        c.drawImage(ImageReader(io.BytesIO(_cover_png())), 40, 40, width=W - 80, height=H - 80)
        c.showPage()
    c.save()


# --------------------------------------------------------------- EPUB ----

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""


def _xhtml(title: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
        f"<head><title>{title}</title></head><body>{body}</body></html>"
    )


PROMO = '<p>Get more free books at <a href="http://www.free-ebooks.example">www.free-ebooks.example</a></p>'


def make_junk_epub(path: Path, drm: bool = False) -> None:
    chapters = load_excerpt()
    files: dict[str, str] = {}
    files["cover.xhtml"] = _xhtml("Cover", '<div><img src="images/cover.png" alt="Cover"/></div>')
    files["promo.xhtml"] = _xhtml(
        "Free ebooks",
        '<p>Download more free ebooks at <a href="http://www.free-ebooks.example">www.free-ebooks.example</a></p>'
        '<p><a href="http://www.free-ebooks.example">Visit www.free-ebooks.example</a></p>',
    )
    files["title.xhtml"] = _xhtml(
        "Title", '<h1 class="title">A CHRISTMAS CAROL</h1><h2>Charles Dickens</h2>'
    )
    files["copyright.xhtml"] = _xhtml(
        "Copyright", "<h2>Copyright</h2><p>This text is in the public domain.</p>"
    )
    for ci in range(3):
        title, paras = chapters[min(ci, len(chapters) - 1)]
        if ci == 2:
            title, paras = "STAVE THREE.", chapters[1][1][4:8]
        body = f"<h2>{title}</h2>"
        if ci == 0:
            body += (
                '<div class="epigraph"><p>“A merry Christmas, uncle! God save you!”</p>'
                "<p>— Fred</p></div>"
            )
        for pi, p in enumerate(paras[:8]):
            body += f"<p>{p}</p>"
            if pi == 2:
                body += PROMO
        if ci == 1:
            body += "<p>* * *</p>"
        files[f"ch{ci + 1}.xhtml"] = _xhtml(title, body)
    files["nav.xhtml"] = _xhtml(
        "Contents",
        '<nav epub:type="toc"><h1>Contents</h1><ol>'
        '<li><a href="title.xhtml">Title</a></li>'
        '<li><a href="ch1.xhtml">Stave One</a></li>'
        '<li><a href="ch2.xhtml">Stave Two</a></li>'
        '<li><a href="ch3.xhtml">Stave Three</a></li>'
        "</ol></nav>",
    )
    spine = ["cover", "promo", "title", "copyright", "nav", "ch1", "ch2", "ch3"]
    manifest = "".join(
        f'<item id="{n}" href="{n}.xhtml" media-type="application/xhtml+xml"'
        + (' properties="nav"' if n == "nav" else "")
        + "/>"
        for n in spine
    )
    manifest += '<item id="cover-img" href="images/cover.png" media-type="image/png" properties="cover-image"/>'
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        '<dc:identifier id="id">urn:plainread:junk</dc:identifier>'
        "<dc:title>A Christmas Carol</dc:title><dc:creator>Charles Dickens</dc:creator>"
        "<dc:language>en</dc:language></metadata>"
        f"<manifest>{manifest}</manifest><spine>"
        + "".join(f'<itemref idref="{n}"/>' for n in spine)
        + "</spine></package>"
    )
    with zipfile.ZipFile(path, "w") as z:
        zi = zipfile.ZipInfo("mimetype", date_time=(2020, 1, 1, 0, 0, 0))
        z.writestr(zi, "application/epub+zip", compress_type=zipfile.ZIP_STORED)

        def put(name, data):
            zi = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            z.writestr(zi, data, compress_type=zipfile.ZIP_DEFLATED)

        put("META-INF/container.xml", CONTAINER)
        if drm:
            put(
                "META-INF/encryption.xml",
                '<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
                'xmlns:enc="http://www.w3.org/2001/04/xmlenc#">'
                '<enc:EncryptedData><enc:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>'
                '<enc:CipherData><enc:CipherReference URI="OEBPS/ch1.xhtml"/></enc:CipherData>'
                "</enc:EncryptedData></encryption>",
            )
        put("OEBPS/content.opf", opf)
        put("OEBPS/images/cover.png", _cover_png())
        for name, data in files.items():
            put(f"OEBPS/{name}", data)


def main() -> None:
    make_junk_pdf(HERE / "junk.pdf")
    make_scanned_pdf(HERE / "scanned.pdf")
    make_junk_epub(HERE / "junk.epub")
    make_junk_epub(HERE / "drm.epub", drm=True)
    print("fixtures written")


if __name__ == "__main__":
    main()
