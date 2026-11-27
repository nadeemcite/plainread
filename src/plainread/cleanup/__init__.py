"""Cleanup: normalise text, detect injected junk, remove it, and report everything."""

from __future__ import annotations

import copy
import re
from collections import defaultdict

from .detect import detect
from .judge import judge
from .normalize import normalize_book
from .patterns import load_blocklist
from .protect import can_remove, mark_protected
from .report import CleanupReport, ReportItem

REMOVE_AT = 0.8
AMBIGUOUS_AT = 0.5


def run_cleanup(book, settings, llm=None) -> tuple[object, CleanupReport]:
    """Returns a new cleaned Book and its CleanupReport. The input is not changed."""
    book = copy.deepcopy(book)
    report = CleanupReport(
        title=book.title, keep_all=settings.keep_all, reader_log=list(book.reader_log)
    )

    mark_protected(book)
    book, stats = normalize_book(book)
    report.normalisation = {k: v for k, v in stats.as_dict().items() if v}

    blocklist = load_blocklist(settings.blocklist_file)
    cands, spans = detect(book, blocklist)

    blocks = list(book.all_blocks())
    index = {b.id: i for i, b in enumerate(blocks)}
    by_id = {b.id: b for b in blocks}
    remove_ids: set[str] = set()
    use_judge = settings.llm_judge and llm is not None

    for bid, c in cands.items():
        b = by_id[bid]
        if c.score < AMBIGUOUS_AT:
            continue
        item = ReportItem(bid, c.location, c.best_reason, round(c.score, 2), b.text, "", c.reasons)
        if c.score >= REMOVE_AT:
            if not can_remove(b, c):
                item.action = "protected_kept"
            elif settings.keep_all:
                item.action = "keep_all"
            else:
                item.action = "removed"
                remove_ids.add(bid)
        else:
            if use_judge and not b.protected and not settings.keep_all:
                i = index[bid]
                before = "\n".join(x.text for x in blocks[max(0, i - 2) : i])
                after = "\n".join(x.text for x in blocks[i + 1 : i + 3])
                verdict, why = judge(
                    llm, settings.effective_judge_model, before, b.text, after, c.reasons
                )
                report.judged += 1
                item.judge_reason = why
                if verdict == "REMOVE":
                    item.action = "judged_remove"
                    remove_ids.add(bid)
                else:
                    item.action = "judged_keep"
            else:
                item.action = "ambiguous_kept"
        report.items.append(item)

    # Inline spans: remove only the matched text, keep the paragraph.
    spans_by_block = defaultdict(list)
    for s in spans:
        if s.block_id not in remove_ids:
            spans_by_block[s.block_id].append(s)
    for bid, ss in spans_by_block.items():
        b = by_id[bid]
        for s in ss:
            report.items.append(
                ReportItem(
                    bid,
                    s.location,
                    s.best_reason,
                    round(s.score, 2),
                    s.text,
                    "keep_all" if settings.keep_all else "span_removed",
                    s.reasons,
                )
            )
        if settings.keep_all:
            continue
        text = b.text
        for s in sorted(ss, key=lambda s: s.span[0], reverse=True):
            a, e = s.span
            text = text[:a] + " " + text[e:]
        b.text = _tidy(text)
        if b.html:
            for s in ss:
                b.html = _tidy(b.html.replace(s.text, " "))

    for ch in book.chapters:
        ch.blocks = [b for b in ch.blocks if b.id not in remove_ids]
    book.chapters = [ch for ch in book.chapters if ch.blocks]

    report.items.sort(key=lambda it: index.get(it.block_id, 0))
    report.protected = _protected_summary(book)
    return book, report


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r" +([,.;:!?])", r"\1", text)
    return text.strip()


def _protected_summary(book) -> dict[str, list[str]]:
    names = {
        "cover": "cover",
        "title_page": "title page",
        "toc": "toc",
        "copyright": "copyright",
        "epigraph": "epigraph",
    }
    out: dict[str, list[str]] = {}
    for b in book.all_blocks():
        if b.kind in names and b.protected:
            out.setdefault(names[b.kind], []).append(b.source_loc)
    return out
