"""Plainread CLI: convert, clean, estimate."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from .readers import InputError, read_book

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


@app.command()
def convert(input: str) -> None:
    """Clean, chunk, rewrite and write outputs."""
    typer.echo("not yet")


@app.command()
def clean(
    input: Path,
    dry_run: bool = typer.Option(False, "--dry-run"),
    keep_all: bool = typer.Option(False, "--keep-all"),
) -> None:
    """Cleanup only."""
    try:
        book = read_book(input)
    except InputError as e:
        _fail(1, str(e))
    print_structure(book)


@app.command()
def estimate(input: str) -> None:
    """Estimate chunks, tokens, time and cost."""
    typer.echo("not yet")


if __name__ == "__main__":
    app()
