"""Read -> clean -> chunk -> rewrite -> write. Shared by every CLI command."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import prompts
from .checkpoint import Checkpoint, atomic_write_json, atomic_write_text, chunk_cache_keys
from .chunking import Chunk, make_chunks, preview_markdown
from .cleanup import run_cleanup
from .cleanup.report import CleanupReport
from .estimate import make_estimate
from .model import Book, slugify
from .readers import read_book
from .rewrite import Rewriter, RunResult, apply_outputs
from .writers import OutputInfo, english_notice, output_title, safe_filename, translated_notice_en

log = logging.getLogger("plainread")

TRANSLATION_WARNING = (
    "Translation quality depends a lot on the model. Some models handle some languages poorly. "
    "Try `--sample 3` first and read the result before running the whole book."
)
EXIT_OK, EXIT_INPUT, EXIT_CONFIG, EXIT_API, EXIT_REVIEW, EXIT_STOPPED = 0, 1, 2, 3, 4, 130


class StopRun(Exception):
    """Stop with an exit code and a message (no traceback)."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Prepared:
    raw: Book
    book: Book
    report: CleanupReport
    chunks: list[Chunk]


@dataclass
class ConvertResult:
    exit_code: int
    files: list[Path] = field(default_factory=list)
    run: RunResult | None = None
    messages: list[str] = field(default_factory=list)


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


def write_books(book: Book, info: OutputInfo, out_dir: Path, formats, say=print) -> list[Path]:
    from .writers.epub import write_epub
    from .writers.html import write_html
    from .writers.markdown import write_markdown

    out_dir.mkdir(parents=True, exist_ok=True)
    base = safe_filename(output_title(book.title, info))
    files: list[Path] = []
    epub_path = html_path = None
    if "epub" in formats:
        epub_path = write_epub(book, info, out_dir / f"{base}.epub")
        files.append(epub_path)
    if "md" in formats:
        files.append(write_markdown(book, info, out_dir / f"{base}.md"))
    if "html" in formats or "pdf" in formats:
        html_path = write_html(book, info, out_dir / f"{base}.html")
        if "html" in formats:
            files.append(html_path)
    if "pdf" in formats:
        from .writers.pdf import write_pdf

        pdf, msg = write_pdf(html_path, epub_path, out_dir / f"{base}.pdf")
        say(msg)
        if pdf:
            files.append(pdf)
        if "html" not in formats and html_path and html_path.exists():
            html_path.unlink()
    return files


def make_notice(book: Book, settings, llm) -> str:
    model = settings.model
    if not settings.translating:
        return english_notice(book.title, book.authors, settings.level, model)
    en = translated_notice_en(
        book.title, book.authors, settings.level, model, settings.language_name
    )
    try:
        text, _ = llm.chat(
            [
                {
                    "role": "user",
                    "content": f"Translate into simple {settings.language_name}. Return only the translation.\n\n{en}",
                }
            ],
            model=settings.model,
            temperature=0.0,
            max_tokens=400,
        )
        text = text.strip()
        if text and text != en:
            return f"{text}\n\n{en}"
    except Exception as e:  # the English notice is always there
        log.debug("notice translation failed: %s", type(e).__name__)
    return en


def run_convert(
    input_path: Path,
    settings,
    llm,
    out_dir: Path | None = None,
    work_dir: Path | None = None,
    resume: bool = False,
    restart: bool = False,
    sample: int | None = None,
    dry_run: bool = False,
    confirm=None,
    ask_checkpoint=None,
    say=print,
    progress=None,
) -> ConvertResult:
    """The full convert command. `confirm(text) -> bool`, `ask_checkpoint() -> 'resume'|'restart'|None`."""
    if settings.translating:
        say(TRANSLATION_WARNING)
    prep = prepare(input_path, settings, llm=llm)
    out_dir = Path(out_dir) if out_dir else default_out_dir(input_path, prep.raw)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = list(prep.report.write(out_dir))
    est = make_estimate(prep.book, prep.chunks, settings, prep.raw)

    if dry_run:
        preview = out_dir / "chunks_preview.md"
        atomic_write_text(preview, preview_markdown(prep.book, prep.chunks, 3))
        files.append(preview)
        say(est.text())
        return ConvertResult(EXIT_OK, files)

    pv = prompts.versions()
    work_root = Path(work_dir) if work_dir else out_dir.parent / ".plainread"
    ck = Checkpoint(work_root, prep.raw.source_sha256, settings.settings_hash(pv))
    if restart:
        ck.reset()
    elif ck.exists() and not resume:
        choice = ask_checkpoint() if ask_checkpoint else None
        if choice == "resume":
            resume = True
        elif choice == "restart":
            ck.reset()
        else:
            raise StopRun(
                EXIT_CONFIG,
                f"A saved run exists in {ck.dir}. Use --resume to continue it or --restart to start over.",
            )
    if resume and not ck.exists() and ck.siblings():
        say(
            "Settings differ from the saved run, starting fresh. Use the same flags to resume the old run."
        )
    ck.ensure()
    keys = chunk_cache_keys(prep.chunks, settings, pv)
    state = {
        "settings": settings.public_dict(),
        "prompt_versions": pv,
        "chunk_count": len(prep.chunks),
        "done": 0,
        "status": "running",
        "input_name": Path(input_path).name,
    }
    ck.write_state(state)
    ck.save_book("book.raw.json", prep.raw)
    ck.save_book("book.clean.json", prep.book)
    ck.save_plan(prep.chunks)

    say(est.text())
    if confirm is not None and not confirm("Start?"):
        raise StopRun(EXIT_OK, "Not started.")

    if hasattr(llm, "check"):
        llm.check()  # fail fast on a bad URL, key or model

    t_start = time.monotonic()
    measured: dict = {"n": 0, "out": 0, "sec": 0.0, "printed": False}

    def on_chunk(chunk, record):
        state["done"] = chunk.index
        ck.write_state(state)
        measured["n"] += 1
        measured["out"] += record["usage"].get("completion_tokens", 0)
        measured["sec"] += record["usage"].get("seconds", 0)
        if progress:
            progress(chunk, record, min(sample or len(prep.chunks), len(prep.chunks)))
        if measured["n"] == 3 and not measured["printed"] and measured["sec"] > 0:
            measured["printed"] = True
            speed = measured["out"] / measured["sec"] if measured["sec"] else 0
            if speed > 0:
                remaining = len(prep.chunks) - chunk.index
                per_chunk = measured["sec"] / 3
                say(
                    f"Measured speed: {speed:.1f} output tokens/sec. "
                    f"About {_fmt_dur(per_chunk * remaining)} left for {remaining} chunks."
                )

    rw = Rewriter(prep.book, prep.chunks, settings, llm, ck, keys, on_chunk=on_chunk)
    try:
        run = rw.run(resume=resume, sample=sample)
    except KeyboardInterrupt:
        state["status"] = "stopped"
        ck.write_state(state)
        raise
    except Exception:
        state["status"] = "failed"
        ck.write_state(state)
        raise
    elapsed = time.monotonic() - t_start
    state["status"] = "sample" if run.stopped_early else "done"
    ck.write_state(state)

    out_book = apply_outputs(prep.book, run.outputs, only_done=bool(sample))
    info = OutputInfo(
        level=settings.level,
        language_code=settings.lang if settings.translating else (prep.raw.language or "en"),
        language_name=settings.language_name if settings.translating else None,
        model=settings.model,
        notice=make_notice(prep.raw, settings, llm),
        sample=bool(sample),
    )
    files += write_books(out_book, info, out_dir, settings.formats, say=say)
    files.append(write_run_report(out_dir, prep, run, settings, elapsed, est))
    atomic_write_json(ck.dir / "outputs.json", {"files": [str(f) for f in files]})
    code = EXIT_REVIEW if run.needs_review else EXIT_OK
    return ConvertResult(code, files, run)


def _fmt_dur(sec: float) -> str:
    m = int(round(sec / 60))
    h, m = divmod(m, 60)
    return f"{h}h {m}m" if h else f"{max(m, 1)}m"


def write_run_report(
    out_dir: Path, prep: Prepared, run: RunResult, settings, elapsed: float, est
) -> Path:
    recs = run.records
    tin = sum(r["usage"].get("prompt_tokens", 0) for r in recs)
    tout = sum(r["usage"].get("completion_tokens", 0) for r in recs)
    secs = sum(r["usage"].get("seconds", 0) for r in recs)
    repairs = sum(1 for r in recs if r.get("attempts", 1) > 1)
    n = max(1, len(recs))
    passed = len(recs) - len(run.needs_review)
    first_try = sum(1 for r in recs if r.get("attempts", 1) == 1 and r not in run.needs_review)
    lines = [
        f"# Run report: {prep.raw.title}",
        "",
        f"- Model: {settings.model} (memory and judge: {settings.effective_judge_model})",
        f"- Level: {settings.level}"
        + (f", language: {settings.language_name}" if settings.translating else ""),
        f"- Chunks: {len(recs)} of {len(prep.chunks)} done ({run.reused} reused from checkpoint)",
        f"- Passed all checks: {passed} of {len(recs)} chunks ({100 * passed / n:.1f}%); "
        f"{first_try} on the first try, {passed - first_try} after one repair",
        f"- Repairs: {repairs}",
        f"- Needs review: {len(run.needs_review)}",
        f"- Tokens: {tin:,} input, {tout:,} output (real numbers from the API where it sent them)",
        f"- Model time: {_fmt_dur(secs)}; this run took {_fmt_dur(elapsed)}",
        f"- Estimate before the run: {est.input_tokens:,} input, {est.output_tokens:,} output",
        "",
    ]
    metrics = None if settings.translating else _level_metrics(prep, run)
    if metrics:
        lines += ["## Reading level", "", metrics, ""]
    lines += ["## Needs review", ""]
    if run.needs_review:
        lines += [
            "Search the book for `[not simplified]` to find blocks that kept their original text.",
            "",
        ]
        lines += ["| Chunk | Chapter | Problems |", "|---|---|---|"]
        for r in run.needs_review:
            probs = "; ".join(r["checks"].get("problems", []) + r["checks"].get("review", []))
            lines.append(
                f"| {r['chunk_index']} | {r.get('chapter_title', '')} | {probs.replace('|', '/')} |"
            )
    else:
        lines.append("None.")
    warns = [(r["chunk_index"], w) for r in recs for w in r["checks"].get("warnings", [])]
    lines += ["", "## Warnings", ""]
    lines += [f"- chunk {i}: {w}" for i, w in warns[:200]] or ["None."]
    path = out_dir / "run_report.md"
    atomic_write_text(path, "\n".join(lines) + "\n")
    return path


def _level_metrics(prep: Prepared, run: RunResult) -> str | None:
    try:
        import textstat  # type: ignore
        from wordfreq import zipf_frequency  # type: ignore
    except ImportError:
        return None
    done = [b for c in prep.chunks[: len(run.records)] for b in c.blocks]
    if not done:
        return None
    src = " ".join(b.text for b in done)
    out = " ".join(run.outputs.get(b.id, "") for b in done)

    def rare(text: str) -> float:
        import re

        words = re.findall(r"[a-zA-Z']+", text.lower())
        return sum(1 for w in words if zipf_frequency(w, "en") < 3.5) / max(1, len(words))

    return (
        f"| | Source | Output |\n|---|---|---|\n"
        f"| Flesch reading ease | {textstat.flesch_reading_ease(src):.1f} | {textstat.flesch_reading_ease(out):.1f} |\n"
        f"| Rare-word rate | {rare(src):.1%} | {rare(out):.1%} |"
    )
