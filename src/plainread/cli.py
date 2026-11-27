"""Plainread CLI: convert, clean, estimate."""

from __future__ import annotations

import typer

app = typer.Typer(add_completion=False, help="Rewrite books in plain, easy English.")


@app.command()
def convert(input: str) -> None:
    """Clean, chunk, rewrite and write outputs."""
    typer.echo("not yet")


@app.command()
def clean(input: str) -> None:
    """Cleanup only."""
    typer.echo("not yet")


@app.command()
def estimate(input: str) -> None:
    """Estimate chunks, tokens, time and cost."""
    typer.echo("not yet")


if __name__ == "__main__":
    app()
