"""Plainread CLI: convert, clean, estimate."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.progress import BarColumn, Progress, TextColumn, TimeElapsedColumn, TimeRemainingColumn
from rich.table import Table

from .config import LANGUAGES, ConfigError, load_settings
from .estimate import make_estimate
from .llm import LLMClient, LLMError, LLMRejected
from .pipeline import (
    EXIT_API,
    EXIT_CONFIG,
    EXIT_INPUT,
    EXIT_STOPPED,
    StopRun,
    default_out_dir,
    prepare,
    run_convert,
    write_books,
    write_dry_run_files,
)
from .readers import InputError
from .writers import OutputInfo

app = typer.Typer(add_completion=False, help="Rewrite books in plain, easy English.")
console = Console()


def _fail(code: int, msg: str):
    console.print(f"[red]{msg}[/red]", highlight=False)
    raise typer.Exit(code)


def _say(msg: str) -> None:
    console.print(msg, highlight=False)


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
        _fail(EXIT_CONFIG, str(e))


def _logging(verbose: bool, settings=None) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.WARNING,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    for noisy in ("httpx", "httpx2", "openai", "pdfminer", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if verbose and settings is not None:
        logging.getLogger("plainread").debug(
            "config: %s model=%s", settings.debug_env_line(), settings.model
        )


@app.command()
def convert(
    input: Path = typer.Argument(..., help="Path to .pdf or .epub"),
    out: Path | None = typer.Option(None, "-o", "--out", help="Output folder"),
    level: str = typer.Option("B1", "--level", help="A2, B1 or B2"),
    lang: str | None = typer.Option(None, "--lang", help="Target language code, e.g. hi, es"),
    format: str = typer.Option("epub,md", "--format", help="Any of epub, md, html, pdf"),
    max_chunk_tokens: int = typer.Option(1500, "--max-chunk-tokens"),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="No rewriting: report, preview, estimate"
    ),
    resume: bool = typer.Option(False, "--resume", help="Reuse finished chunks"),
    restart: bool = typer.Option(False, "--restart", help="Replace an existing checkpoint"),
    sample: int | None = typer.Option(None, "--sample", help="Only the first N chunks"),
    llm_judge: bool = typer.Option(False, "--llm-judge"),
    blocklist: Path | None = typer.Option(None, "--blocklist"),
    keep_all: bool = typer.Option(False, "--keep-all"),
    verse: str = typer.Option("both", "--verse", help="keep, rewrite or both"),
    model: str | None = typer.Option(None, "--model", help="Override PLAINREAD_MODEL"),
    rpm: int | None = typer.Option(None, "--rpm", help="Override PLAINREAD_RPM"),
    tokens_per_sec: float | None = typer.Option(None, "--tokens-per-sec"),
    work_dir: Path | None = typer.Option(None, "--work-dir", help="Checkpoint folder"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask before starting"),
    verbose: bool = typer.Option(False, "--verbose"),
) -> None:
    """Clean, chunk, rewrite and write outputs."""
    if resume and restart:
        _fail(EXIT_CONFIG, "Use --resume or --restart, not both.")
    if sample is not None and sample < 1:
        _fail(EXIT_CONFIG, "--sample must be 1 or more.")
    s = _settings(
        level=level,
        lang=lang,
        formats=format,
        max_chunk_tokens=max_chunk_tokens,
        llm_judge=llm_judge,
        blocklist_file=blocklist,
        keep_all=keep_all,
        verse=verse,
        model=model,
        rpm=rpm,
        tokens_per_sec=tokens_per_sec,
    )
    _logging(verbose, s)
    if s.lang and s.lang not in LANGUAGES:
        _say(
            f"[yellow]Unknown language code {s.lang!r}; it will be used as-is in the prompt.[/yellow]"
        )
    llm = None
    if not dry_run or llm_judge:
        try:
            s.require_api()
        except ConfigError as e:
            _fail(EXIT_CONFIG, str(e))
        llm = LLMClient(s)

    interactive = sys.stdin.isatty()

    def confirm(q: str) -> bool:
        if yes:
            return True
        if not interactive:
            raise StopRun(EXIT_CONFIG, "Not a terminal: add --yes to start without asking.")
        return typer.confirm(q, default=False)

    def ask_checkpoint():
        if not interactive:
            return None
        ans = typer.prompt("A saved run exists. [r]esume, re[s]tart or [q]uit?", default="r")
        return {"r": "resume", "s": "restart"}.get(ans.strip().lower()[:1])

    with Progress(
        TextColumn("[bold]{task.description}"),
        BarColumn(),
        TextColumn("{task.completed}/{task.total}"),
        TimeElapsedColumn(),
        TimeRemainingColumn(),
        console=console,
        transient=False,
        disable=dry_run,
    ) as bar:
        task = {"id": None}

        def progress(chunk, record, total):
            if task["id"] is None:
                task["id"] = bar.add_task("Rewriting", total=total, completed=chunk.index - 1)
            bar.update(
                task["id"],
                completed=chunk.index,
                description=f"Chunk {chunk.index}/{total}: {chunk.chapter_title[:30]}",
            )

        try:
            res = run_convert(
                input,
                s,
                llm,
                out_dir=out,
                work_dir=work_dir,
                resume=resume,
                restart=restart,
                sample=sample,
                dry_run=dry_run,
                confirm=None if dry_run else confirm,
                ask_checkpoint=ask_checkpoint,
                say=_say,
                progress=progress,
            )
        except InputError as e:
            _fail(EXIT_INPUT, str(e))
        except StopRun as e:
            if e.code:
                _fail(e.code, e.message)
            _say(e.message)
            raise typer.Exit(0) from None
        except LLMRejected as e:
            _fail(EXIT_CONFIG, str(e))
        except LLMError as e:
            _fail(EXIT_API, f"{e}\nProgress is saved. Run again with --resume to continue.")
        except KeyboardInterrupt:
            _say("\nStopped. Run again with --resume to continue.")
            raise typer.Exit(EXIT_STOPPED) from None
        except OSError as e:
            _fail(EXIT_INPUT, f"Could not write files: {e}")
    for f in res.files:
        _say(f"Wrote {f}")
    if res.run and res.run.needs_review:
        _say(
            f"[yellow]{len(res.run.needs_review)} chunk(s) need review. See run_report.md.[/yellow]"
        )
    raise typer.Exit(res.exit_code)


@app.command()
def clean(
    input: Path = typer.Argument(..., help="Path to .pdf or .epub"),
    out: Path | None = typer.Option(None, "-o", "--out", help="Output folder"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Report only, change nothing"),
    llm_judge: bool = typer.Option(False, "--llm-judge", help="Ask the model about unclear cases"),
    blocklist: Path | None = typer.Option(None, "--blocklist", help="Extra blocklist patterns"),
    keep_all: bool = typer.Option(False, "--keep-all", help="Turn off cleanup removals"),
    verbose: bool = typer.Option(False, "--verbose"),
) -> None:
    """Cleanup only. Without --dry-run, writes the cleaned book as EPUB and Markdown."""
    s = _settings(keep_all=keep_all, llm_judge=llm_judge, blocklist_file=blocklist)
    _logging(verbose, s)
    llm = None
    if llm_judge:
        try:
            s.require_api()
        except ConfigError as e:
            _fail(EXIT_CONFIG, str(e))
        llm = LLMClient(s)
    try:
        prep = prepare(input, s, llm=llm)
    except InputError as e:
        _fail(EXIT_INPUT, str(e))
    except (LLMRejected, LLMError) as e:
        _fail(EXIT_API, str(e))
    out_dir = out or default_out_dir(input, prep.raw)
    print_structure(prep.book)
    files = write_dry_run_files(prep, out_dir)
    if not dry_run:
        info = OutputInfo(
            level=None,
            language_code=prep.book.language,
            language_name=None,
            model=None,
            notice=None,
        )
        files += write_books(prep.book, info, out_dir, ("epub", "md"), say=_say)
    r = prep.report
    _say(
        f"Removed {len(r.removed)} items, kept {len(r.suspicious)} ambiguous items, {r.judged} judged by LLM."
    )
    for f in files:
        _say(f"Wrote {f}")


@app.command()
def estimate(
    input: Path = typer.Argument(..., help="Path to .pdf or .epub"),
    level: str = typer.Option("B1", "--level"),
    lang: str | None = typer.Option(None, "--lang"),
    max_chunk_tokens: int = typer.Option(1500, "--max-chunk-tokens"),
    tokens_per_sec: float | None = typer.Option(None, "--tokens-per-sec"),
) -> None:
    """Estimate chunks, tokens, time and cost without calling the model."""
    s = _settings(
        level=level, lang=lang, max_chunk_tokens=max_chunk_tokens, tokens_per_sec=tokens_per_sec
    )
    try:
        prep = prepare(input, s)
    except InputError as e:
        _fail(EXIT_INPUT, str(e))
    _say(make_estimate(prep.book, prep.chunks, s, prep.raw).text())


if __name__ == "__main__":
    app()
