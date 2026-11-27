from typer.testing import CliRunner

from plainread.cli import app

from .conftest import FIX

runner = CliRunner()


def clean_env(monkeypatch, tmp_path):
    for k in ("PLAINREAD_BASE_URL", "PLAINREAD_API_KEY", "PLAINREAD_MODEL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(tmp_path)  # no .env here


def test_help():
    r = runner.invoke(app, ["--help"])
    assert r.exit_code == 0 and "convert" in r.output


def test_scanned_pdf_exit_1(monkeypatch, tmp_path):
    clean_env(monkeypatch, tmp_path)
    r = runner.invoke(app, ["estimate", str(FIX / "scanned.pdf")])
    assert r.exit_code == 1 and "ocrmypdf" in r.output


def test_drm_exit_1(monkeypatch, tmp_path):
    clean_env(monkeypatch, tmp_path)
    r = runner.invoke(app, ["clean", str(FIX / "drm.epub"), "--dry-run"])
    assert r.exit_code == 1 and "DRM" in r.output


def test_missing_env_exit_2(monkeypatch, tmp_path):
    clean_env(monkeypatch, tmp_path)
    r = runner.invoke(app, ["convert", str(FIX / "junk.epub"), "-o", str(tmp_path / "o"), "--yes"])
    assert r.exit_code == 2 and "PLAINREAD_BASE_URL" in r.output and ".env.example" in r.output


def test_bad_level_exit_2(monkeypatch, tmp_path):
    clean_env(monkeypatch, tmp_path)
    r = runner.invoke(app, ["estimate", str(FIX / "junk.epub"), "--level", "C2"])
    assert r.exit_code == 2


def test_dry_run_needs_no_env(monkeypatch, tmp_path):
    clean_env(monkeypatch, tmp_path)
    r = runner.invoke(
        app, ["convert", str(FIX / "junk.pdf"), "-o", str(tmp_path / "o"), "--dry-run"]
    )
    assert r.exit_code == 0, r.output
    assert (tmp_path / "o" / "cleanup_report.md").exists()
    assert (tmp_path / "o" / "chunks_preview.md").exists()
    assert "Chunks:" in r.output


def test_clean_writes_books(monkeypatch, tmp_path):
    clean_env(monkeypatch, tmp_path)
    r = runner.invoke(app, ["clean", str(FIX / "junk.epub"), "-o", str(tmp_path / "o")])
    assert r.exit_code == 0, r.output
    assert list((tmp_path / "o").glob("*(Plainread cleaned).epub"))
    assert list((tmp_path / "o").glob("*(Plainread cleaned).md"))


def test_estimate_output(monkeypatch, tmp_path):
    clean_env(monkeypatch, tmp_path)
    r = runner.invoke(app, ["estimate", str(FIX / "christmas_carol.epub")])
    assert r.exit_code == 0
    for label in (
        "Book:",
        "After cleanup:",
        "Chunks:",
        "Model calls:",
        "Tokens (est.):",
        "Time (est.):",
        "Cost (est.):",
    ):
        assert label in r.output
