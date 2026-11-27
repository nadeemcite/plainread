"""cleanup_report.md and cleanup_report.json."""

from __future__ import annotations

import json
import re
from collections import Counter, OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..checkpoint import atomic_write_text


@dataclass
class ReportItem:
    block_id: str
    location: str
    rule: str
    score: float
    text: str
    action: str  # removed | span_removed | ambiguous_kept | judged_remove | judged_keep | protected_kept | keep_all
    reasons: list[str] = field(default_factory=list)
    judge_reason: str | None = None


@dataclass
class CleanupReport:
    title: str
    items: list[ReportItem] = field(default_factory=list)
    protected: dict[str, list[str]] = field(default_factory=dict)
    normalisation: dict[str, int] = field(default_factory=dict)
    reader_log: list[dict] = field(default_factory=list)
    judged: int = 0
    keep_all: bool = False

    @property
    def removed(self) -> list[ReportItem]:
        return [i for i in self.items if i.action in ("removed", "span_removed", "judged_remove")]

    @property
    def suspicious(self) -> list[ReportItem]:
        return [
            i
            for i in self.items
            if i.action in ("ambiguous_kept", "judged_keep", "protected_kept", "keep_all")
        ]

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "summary": {
                "removed": len(self.removed),
                "kept_ambiguous": len(self.suspicious),
                "judged_by_llm": self.judged,
                "keep_all": self.keep_all,
            },
            "items": [asdict(i) for i in self.items],
            "protected": self.protected,
            "normalisation": self.normalisation,
            "reader_log": self.reader_log,
        }

    def write(self, out_dir: Path) -> tuple[Path, Path]:
        out_dir = Path(out_dir)
        md = out_dir / "cleanup_report.md"
        js = out_dir / "cleanup_report.json"
        atomic_write_text(js, json.dumps(self.to_dict(), ensure_ascii=False, indent=2))
        atomic_write_text(md, self.to_markdown())
        return md, js

    def to_markdown(self) -> str:
        lines = [f"# Cleanup report: {self.title}", ""]
        lines.append(
            f"Removed {len(self.removed)} items, kept {len(self.suspicious)} ambiguous items, "
            f"{self.judged} judged by LLM."
            + (" `--keep-all` was on, so nothing was removed." if self.keep_all else "")
        )
        lines.append("")
        groups = group_items(self.removed)
        if groups:
            lines += [
                "| # | Location | Rule | Score | Text |",
                "|---|----------|------|-------|------|",
            ]
            for n, g in enumerate(groups, 1):
                lines.append(
                    f"| {n} | {g['location']} | {g['rule']} | {g['score']:.2f} | {_cell(g['text'])} |"
                )
            lines.append("")
        sus = group_items(self.suspicious)
        lines += ["## Kept but suspicious (please check)", ""]
        if sus:
            lines += ["| Location | Rule | Score | Text | Why kept |", "|---|---|---|---|---|"]
            for g in sus:
                lines.append(
                    f"| {g['location']} | {g['rule']} | {g['score']:.2f} | {_cell(g['text'])} | {g['why']} |"
                )
        else:
            lines.append("None.")
        lines += ["", "## Protected blocks", ""]
        if self.protected:
            parts = [f"{k} ({_compress_locs(v)})" if v else k for k, v in self.protected.items()]
            lines.append(", ".join(parts))
        else:
            lines.append("None.")
        lines += ["", "## Normalisation", ""]
        norm = self.normalisation
        lines.append(
            ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in norm.items())
            if norm
            else "Nothing changed."
        )
        if self.reader_log:
            lines += ["", "## Reader notes", ""]
            for g in group_items(
                [
                    ReportItem(
                        "", r.get("location", ""), r.get("rule", ""), 0.0, r.get("text", ""), "log"
                    )
                    for r in self.reader_log
                ]
            ):
                lines.append(f"- {g['rule']}: {g['location']}: `{g['text']}`")
        return "\n".join(lines) + "\n"


def _cell(text: str) -> str:
    t = " ".join(text.split())
    if len(t) > 80:
        t = t[:77] + "..."
    t = t.replace("|", "\\|").replace("`", "'")
    return f"`{t}`"


PAGE_RE = re.compile(r"^page (\d+)(?: \((\w+)\))?")


def _compress_locs(locs: list[str]) -> str:
    pages = []
    other = []
    zones = Counter()
    for loc in locs:
        m = PAGE_RE.match(loc)
        if m:
            pages.append(int(m.group(1)))
            if m.group(2):
                zones[m.group(2)] += 1
        else:
            other.append(loc)
    parts = []
    if pages:
        pages = sorted(set(pages))
        ranges = []
        start = prev = pages[0]
        for p in pages[1:]:
            if p == prev + 1:
                prev = p
                continue
            ranges.append((start, prev))
            start = prev = p
        ranges.append((start, prev))
        rtxt = ", ".join(f"{a}-{b}" if a != b else f"{a}" for a, b in ranges)
        label = "page" if len(pages) == 1 else "pages"
        zone = f" ({'/'.join(zones)})" if zones else ""
        parts.append(f"{label} {rtxt}{zone}")
    if other:
        uniq = list(OrderedDict.fromkeys(o.split("#")[0] for o in other))
        parts.append(", ".join(uniq[:4]) + (f" +{len(uniq) - 4} more" if len(uniq) > 4 else ""))
    return "; ".join(parts)


def group_items(items: list[ReportItem]) -> list[dict]:
    """Same rule family and same text -> one row ('`X` x 312, pages 1-312')."""
    groups: OrderedDict = OrderedDict()
    for it in items:
        family = it.rule.split(" (")[0]
        key = (family, re.sub(r"\d+", "#", " ".join(it.text.lower().split())), it.action)
        groups.setdefault(key, []).append(it)
    out = []
    for (_family, _t, _a), its in groups.items():
        first = its[0]
        text = first.text
        if len(its) > 1:
            distinct = len({i.text for i in its})
            shown = " ".join(first.text.split())[:60]
            if distinct > 1:
                shown = re.sub(r"\d+", "N", shown)
            text = f"{shown} x {len(its)}"
        rule = first.rule if len(first.rule) <= 48 else first.rule[:45] + "..."
        why = {
            "ambiguous_kept": "ambiguous",
            "judged_keep": f"judge: {first.judge_reason or 'KEEP'}",
            "protected_kept": "protected",
            "keep_all": "--keep-all",
        }.get(first.action, "")
        out.append(
            {
                "location": _compress_locs([i.location for i in its]),
                "rule": rule,
                "score": max(i.score for i in its),
                "text": text,
                "count": len(its),
                "why": why,
            }
        )
    return out
