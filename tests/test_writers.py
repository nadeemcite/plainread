import re
import shutil
import subprocess
import zipfile

import pytest
from lxml import etree

from plainread.config import load_settings
from plainread.pipeline import EXIT_OK, EXIT_REVIEW, run_convert
from plainread.readers import read_book

from .conftest import FIX
from .fakes import FailingLLM, FakeLLM

OPF_NS = {"opf": "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"}
SECRET = "sk-test-secret-key-0042"
ENV = {"PLAINREAD_API_KEY": SECRET, "PLAINREAD_BASE_URL": "http://private-host.internal:9999/v1"}


def book_file(res, suffix):
    return next(f for f in res.files if f.suffix == suffix and "(Plainread" in f.name)


def validate_epub(path):
    z = zipfile.ZipFile(path)
    infos = z.infolist()
    assert infos[0].filename == "mimetype"
    assert infos[0].compress_type == zipfile.ZIP_STORED
    assert z.read("mimetype") == b"application/epub+zip"
    container = etree.fromstring(z.read("META-INF/container.xml"))
    opf_path = container.find(".//{*}rootfile").get("full-path")
    opf = etree.fromstring(z.read(opf_path))
    base = opf_path.rsplit("/", 1)[0] + "/"
    names = set(z.namelist())
    manifest = {}
    for it in opf.find("opf:manifest", OPF_NS):
        href = base + it.get("href")
        assert href in names, f"manifest item missing: {href}"
        manifest[it.get("id")] = (href, it.get("media-type"), it.get("properties") or "")
        if it.get("media-type") == "application/xhtml+xml":
            etree.fromstring(z.read(href))  # well-formed XHTML
    spine = [r.get("idref") for r in opf.find("opf:spine", OPF_NS)]
    assert spine and all(s in manifest for s in spine)
    assert any("nav" in p for _, _, p in manifest.values())
    return z, opf, manifest, spine


def convert(tmp_path, name="christmas_carol.epub", fake=None, **kw):
    s = load_settings(
        env=ENV, **{k: v for k, v in kw.items() if k in ("level", "lang", "formats", "verse")}
    )
    fake = fake or FakeLLM()
    opts = {k: v for k, v in kw.items() if k in ("resume", "restart", "sample", "dry_run")}
    res = run_convert(FIX / name, s, fake, out_dir=tmp_path / "out", say=lambda m: None, **opts)
    return res, fake


@pytest.fixture(scope="module")
def carol_run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("carol")
    res, fake = convert(tmp, formats="epub,md,html")
    return tmp, res, fake


def test_epub_valid(carol_run):
    tmp, res, _ = carol_run
    assert res.exit_code == EXIT_OK
    epub = next(f for f in res.files if f.suffix == ".epub")
    assert (
        epub.name
        == "A Christmas Carol in Prose; Being a Ghost Story of Christmas (Plainread B1).epub"
    )
    z, opf, manifest, spine = validate_epub(epub)
    title = opf.find(".//dc:title", OPF_NS).text
    assert title.endswith("(Plainread B1)")
    assert opf.find(".//dc:creator", OPF_NS).text == "Charles Dickens"
    assert opf.find(".//dc:language", OPF_NS).text == "en"


def test_epub_cover_images_byte_for_byte(carol_run, carol):
    tmp, res, _ = carol_run
    epub = next(f for f in res.files if f.suffix == ".epub")
    z = zipfile.ZipFile(epub)
    covers = [href for href, _t, p in validate_epub(epub)[2].values() if "cover-image" in p]
    assert len(covers) == 1
    assert z.read(covers[0]) == carol.assets[carol.cover_image]
    img_data = {z.read(n) for n in z.namelist() if n.endswith(".jpg")}
    for data in carol.assets.values():
        assert data in img_data


def test_epub_toc_matches_chapters_and_notice(carol_run, carol):
    tmp, res, _ = carol_run
    epub = next(f for f in res.files if f.suffix == ".epub")
    z, opf, manifest, spine = validate_epub(epub)
    nav = z.read("OEBPS/nav.xhtml").decode()
    labels = re.findall(r"<a href=\"(c\d+)\.xhtml\">([^<]*)</a>", nav)
    assert [cid for cid, _ in labels] == [c.id for c in carol.chapters]
    assert "STAVE ONE." in [t for _, t in labels]
    assert "x-notice" in spine
    notice = z.read("OEBPS/notice.xhtml").decode()
    assert "It is not the original text" in notice and "gemma4:31b" in notice
    # notice comes after the title page chapter
    title_chapter = next(
        c.id for c in carol.chapters if any(b.kind == "title_page" for b in c.blocks)
    )
    assert spine.index("x-notice") == spine.index(f"x-{title_chapter}") + 1
    assert spine[0] == "x-cover"


def test_every_block_once_in_order(carol_run, carol):
    tmp, res, _ = carol_run
    run = res.run
    expected = [b.id for b in carol.all_blocks() if b.rewrite and b.text.strip()]
    from plainread.chunking import base_id

    got = list(dict.fromkeys(base_id(i) for i in run.outputs))
    assert got == expected


def test_markdown_headings_in_order(carol_run, carol):
    tmp, res, _ = carol_run
    md = book_file(res, ".md").read_text()
    heads = re.findall(r"^## (.+)$", md, re.M)
    assert heads[0] == "Contents"
    assert heads[1:] == [c.title for c in carol.chapters]
    assert (tmp / "out" / "images").is_dir()
    assert "It is not the original text" in md


def test_html_self_contained(carol_run):
    tmp, res, _ = carol_run
    html = next(f for f in res.files if f.suffix == ".html").read_text()
    assert "data:image/jpeg;base64," in html
    assert 'src="images/' not in html


def test_reports_written(carol_run):
    tmp, res, _ = carol_run
    names = {f.name for f in res.files}
    assert {"cleanup_report.md", "cleanup_report.json", "run_report.md"} <= names


def test_no_secret_anywhere(carol_run):
    tmp, res, fake = carol_run
    for f in tmp.rglob("*"):
        if f.is_file():
            data = f.read_bytes()
            assert SECRET.encode() not in data, f
            assert b"private-host.internal" not in data, f
            if f.suffix == ".epub":
                z = zipfile.ZipFile(f)
                for n in z.namelist():
                    assert SECRET.encode() not in z.read(n)


def test_dry_run_makes_no_calls(tmp_path):
    res, fake = convert(tmp_path, dry_run=True)
    assert fake.calls == []
    names = {f.name for f in res.files}
    assert {"cleanup_report.md", "cleanup_report.json", "chunks_preview.md"} <= names
    assert not list((tmp_path / "out").glob("*.epub"))


def test_needs_review_exit_4(tmp_path, carol):
    from plainread.chunking import make_chunks
    from plainread.cleanup import run_cleanup

    book, _ = run_cleanup(carol, load_settings(env={}))
    first = make_chunks(book, 1500)[1].blocks[0].id
    res, _ = convert(tmp_path, fake=FakeLLM(drop_tag_always={first}), sample=3)
    assert res.exit_code == EXIT_REVIEW
    report = (tmp_path / "out" / "run_report.md").read_text()
    assert "| 2 |" in report
    md = book_file(res, ".md").read_text()
    assert "[not simplified]" in md


def test_sample_output(tmp_path):
    res, fake = convert(tmp_path, sample=2)
    assert len([c for c in fake.calls if c["kind"] == "rewrite"]) == 2
    epub = next(f for f in res.files if f.suffix == ".epub")
    assert "sample" in epub.name
    validate_epub(epub)


def test_resume_matches_clean_run(tmp_path, carol):
    from plainread.chunking import make_chunks
    from plainread.cleanup import run_cleanup

    clean_res, _ = convert(tmp_path / "a")
    book, _ = run_cleanup(carol, load_settings(env={}))
    fail_id = make_chunks(book, 1500)[4].blocks[0].id
    from plainread.llm import LLMError

    with pytest.raises(LLMError):
        convert(tmp_path / "b", fake=FailingLLM(fail_id))
    fake = FakeLLM()
    res, _ = convert(tmp_path / "b", fake=fake, resume=True)
    assert len(fake.rewrite_firsts) == len(make_chunks(book, 1500)) - 4
    a = book_file(clean_res, ".md").read_text()
    b = book_file(res, ".md").read_text()
    assert a == b


def test_existing_checkpoint_needs_flag(tmp_path):
    from plainread.pipeline import StopRun

    convert(tmp_path, sample=1)
    with pytest.raises(StopRun, match="--resume"):
        convert(tmp_path, sample=1)
    res, fake = convert(tmp_path, sample=2, restart=True)
    assert len(fake.rewrite_firsts) == 2


def test_translation_mode(tmp_path):
    s = load_settings(env=ENV, lang="hi")
    said = []
    fake = FakeLLM(lang_marker="हिंदी पाठ यहाँ है और यह सरल है")
    res = run_convert(
        FIX / "junk.epub", s, fake, out_dir=tmp_path / "out", sample=2, say=said.append
    )
    assert any("Translation quality depends" in m for m in said)
    epub = next(f for f in res.files if f.suffix == ".epub")
    assert "Hindi" in epub.name
    z, opf, *_ = validate_epub(epub)
    assert opf.find(".//dc:language", OPF_NS).text == "hi"
    sys_prompt = next(c for c in fake.calls if c["kind"] == "rewrite")["messages"][0]["content"]
    assert "simple, easy Hindi" in sys_prompt and "untranslated" in sys_prompt


def test_clean_pdf_end_to_end(tmp_path):
    res, fake = convert(tmp_path, name="junk.pdf", formats="epub,md")
    md = book_file(res, ".md").read_text()
    assert "OCEANOFPDF" not in md.upper()
    assert "WWW.EXAMPLE.ORG/MAPS" in md
    assert "example-ebooks" not in md.lower()
    validate_epub(next(f for f in res.files if f.suffix == ".epub"))


@pytest.mark.skipif(not shutil.which("epubcheck"), reason="epubcheck not installed")
def test_epubcheck(carol_run):
    tmp, res, _ = carol_run
    epub = next(f for f in res.files if f.suffix == ".epub")
    r = subprocess.run(["epubcheck", str(epub)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]


def test_readers_can_read_our_output(carol_run):
    tmp, res, _ = carol_run
    epub = next(f for f in res.files if f.suffix == ".epub")
    again = read_book(epub)
    assert any(c.title == "STAVE ONE." for c in again.chapters)
