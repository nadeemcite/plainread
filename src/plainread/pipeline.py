"""Read -> clean -> chunk, shared by every CLI command."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .checkpoint import atomic_write_text
from .chunking import Chunk, make_chunks, preview_markdown
from .cleanup import run_cleanup
from .cleanup.report import CleanupReport
from .model import Book, slugify
from .readers import read_book


@dataclass
class Prepared:
    raw: Book
    book: Book
    report: CleanupReport
    chunks: list[Chunk]


def default_out_dir(input_path: Path, book: Book | None = None) -> Path:
    slug = slugify(book.title if book else input_path.stem)
    return Path("plainread-out") / slug


def prepare(input_path: Path, settings, llm=None) -> Prepared:
    raw = read_book(input_path)
    book, report = run_cleanup(raw, settings, llm=llm if settings.llm_judge else None)
    chunks = make_chunks(book, settings.max_chunk_tokens, settings.verse)
    return Prepared(raw, book, report, chunks)


def write_dry_run_files(prep: Prepared, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md, js = prep.report.write(out_dir)
    preview = out_dir / "chunks_preview.md"
    atomic_write_text(preview, preview_markdown(prep.book, prep.chunks, 3))
    return [md, js, preview]
