"""A small, stable Python API for using Plainread as a library (for example from a web worker).

    from plainread.api import clean_book, convert_book

    r = clean_book("in.epub", "out/")                    # "Original": cleanup only, no model
    r = convert_book("in.pdf", "out/", level="A2")       # plain English
    r = convert_book("in.epub", "out/", lang="th")       # translation
    r = convert_book("in.epub", "out/", lang="hinglish", keep_terms=True)
    print(r.epub, r.passed, r.chunks)

Settings come from `env` (a dict of PLAINREAD_* values). No .env file is read, so a
server decides where the key comes from. Messages go to `say`, which does nothing by
default, so book text never reaches a log unless the caller asks for it.
Errors are raised as they are: InputError (bad file), ConfigError (bad options),
LLMRejected / LLMError (the model API).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .config import LANGUAGE_ALIASES, LANGUAGES, LEVELS, ConfigError, Settings, load_settings
from .llm import LLMClient, LLMError, LLMRejected
from .pipeline import prepare, run_convert, write_books
from .readers import InputError
from .writers import OutputInfo

__all__ = [
    "BookResult",
    "ConfigError",
    "InputError",
    "LANGUAGES",
    "LEVELS",
    "LLMError",
    "LLMRejected",
    "clean_book",
    "convert_book",
    "make_settings",
]


def _quiet(_msg: str) -> None:
    pass


@dataclass
class BookResult:
    epub: Path
    files: list[Path] = field(default_factory=list)
    chunks: int = 0  # chunks sent to the model (0 for clean_book)
    passed: int = 0  # chunks that passed all checks
    needs_review: int = 0
    exit_code: int = 0  # same meaning as the CLI exit code (0 ok, 4 some chunks need review)


def make_settings(env: dict[str, str] | None = None, **options) -> Settings:
    """Settings from `env` (default: os.environ) plus options such as level, lang, keep_terms."""
    env = dict(os.environ) if env is None else dict(env)
    return load_settings(env=env, load_dotenv_file=False, **options)


def clean_book(
    input_path: str | Path,
    out_dir: str | Path,
    *,
    env: dict[str, str] | None = None,
    say: Callable[[str], None] = _quiet,
) -> BookResult:
    """Cleanup only (promo lines, watermarks, headers and footers, extra spaces). No model."""
    s = make_settings(env, formats=("epub",))
    prep = prepare(Path(input_path), s, llm=None)
    info = OutputInfo(
        level=None,
        language_code=prep.book.language,
        language_name=None,
        model=None,
        notice=None,
    )
    files = write_books(prep.book, info, Path(out_dir), ("epub",), say=say)
    return BookResult(epub=files[0], files=files)


def convert_book(
    input_path: str | Path,
    out_dir: str | Path,
    *,
    level: str = "B1",
    lang: str | None = None,
    keep_terms: bool = False,
    env: dict[str, str] | None = None,
    work_dir: str | Path | None = None,
    progress: Callable | None = None,
    say: Callable[[str], None] = _quiet,
    llm=None,
) -> BookResult:
    """Clean, rewrite (or translate) and write an EPUB. Always starts a fresh run.

    progress(chunk, record, total) is called after each chunk.
    """
    if lang:
        lang = LANGUAGE_ALIASES.get(lang.strip().lower(), lang)
    s = make_settings(env, level=level, lang=lang, keep_terms=keep_terms or None, formats=("epub",))
    if llm is None:
        s.require_api()
        llm = LLMClient(s)
    res = run_convert(
        Path(input_path),
        s,
        llm,
        out_dir=Path(out_dir),
        work_dir=Path(work_dir) if work_dir else None,
        restart=True,
        confirm=None,
        say=say,
        progress=progress,
    )
    epubs = [f for f in res.files if Path(f).suffix == ".epub"]
    if not epubs:
        raise LLMError("no EPUB was written")
    records = res.run.records if res.run else []
    review = len(res.run.needs_review) if res.run else 0
    return BookResult(
        epub=Path(epubs[0]),
        files=[Path(f) for f in res.files],
        chunks=len(records),
        passed=len(records) - review,
        needs_review=review,
        exit_code=res.exit_code,
    )
