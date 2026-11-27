from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures"


def pytest_addoption(parser):
    parser.addoption("--update-golden", action="store_true", help="rewrite tests/golden files")


@pytest.fixture(scope="session", autouse=True)
def _fixtures_exist():
    needed = ["junk.pdf", "scanned.pdf", "junk.epub", "drm.epub"]
    if not all((FIX / n).exists() for n in needed):
        import runpy

        runpy.run_path(str(FIX / "make_fixtures.py"), run_name="__main__")


@pytest.fixture
def update_golden(request):
    return request.config.getoption("--update-golden")


@pytest.fixture(scope="session")
def carol():
    from plainread.readers import read_book

    return read_book(FIX / "christmas_carol.epub")


@pytest.fixture(scope="session")
def junk_pdf_book():
    from plainread.readers import read_book

    return read_book(FIX / "junk.pdf")


@pytest.fixture(scope="session")
def junk_epub_book():
    from plainread.readers import read_book

    return read_book(FIX / "junk.epub")
