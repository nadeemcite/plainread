"""Plainread CLI: convert, clean, estimate."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from .config import ConfigError, load_settings
from .estimate import make_estimate
from .pipeline import default_out_dir, prepare, write_dry_run_files
from .readers import InputError

app = typer.Typer(add_completion=False, help="Rewrite books in plain, easy English.")
console = Console()


def _fail(code: int, msg: str):
    console.print(f"[red]{msg}[/red]")
    raise typer.Exit(code)


def print_structure(book) -> None:
    t = Table(title=f"{book.title} ({book.source_format.upper()})")
    t.add_column("#")
    t.add_column("Chapter")
    t.add_column("Blocks", justify="right")
    t.add_column("Words", justify="right")
    for ch in book.chapters:
        words = sum(len(b.text.split()) for b in ch.blocks)
        flag = " (front)" if ch.is_front_matter else " (back)" if ch.is_back_matter else ""
        t.add_row(ch.id, ch.title + flag, str(len(ch.blocks)), str(words))
    console.print(t)


def _settings(**kw):
    try:
        return load_settings(**kw)
    except ConfigError as e:
        _fail(2, str(e))


@app.command()
def convert(input: str) -> None:
    """Clean, chunk, rewrite and write outputs."""
    typer.echo("not yet")


@app.command()
def clean(
    input: Path = typer.Argument(..., help="Path to .pdf or .epub"),
    out: Path | None = typer.Option(None, "-o", "--out", help="Output folder"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Report only, change nothing"),
    llm_judge: bool = typer.Option(False, "--llm-judge", help="Ask the model about unclear cases"),
    blocklist: Path | None = typer.Option(None, "--blocklist", help="Extra blocklist patterns"),
    keep_all: bool = typer.Option(False, "--keep-all", help="Turn off cleanup removals"),
) -> None:
    """Cleanup only: show (or apply) what would be removed, with no rewriting."""
    s = _settings(keep_all=keep_all, llm_judge=llm_judge, blocklist_file=blocklist)
    try:
        prep = prepare(input, s)
    except InputError as e:
        _fail(1, str(e))
    out_dir = out or default_out_dir(input, prep.raw)
    print_structure(prep.book)
    files = write_dry_run_files(prep, out_dir)
    r = prep.report
    console.print(
        f"Removed {len(r.removed)} items, kept {len(r.suspicious)} ambiguous items, "
        f"{r.judged} judged by LLM."
    )
    for f in files:
        console.print(f"Wrote {f}")


@app.command()
def estimate(
    input: Path = typer.Argument(..., help="Path to .pdf or .epub"),
    level: str = typer.Option("B1", "--level"),
    lang: str | None = typer.Option(None, "--lang"),
    max_chunk_tokens: int = typer.Option(1500, "--max-chunk-tokens"),
) -> None:
    """Estimate chunks, tokens, time and cost without calling the model."""
    s = _settings(level=level, lang=lang, max_chunk_tokens=max_chunk_tokens)
    try:
        prep = prepare(input, s)
    except InputError as e:
        _fail(1, str(e))
    console.print(make_estimate(prep.book, prep.chunks, s, prep.raw).text(), highlight=False)


if __name__ == "__main__":
    app()
