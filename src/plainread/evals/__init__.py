"""Model acceptance evals: run fixed public-domain passages through the real pipeline and score them.

Accuracy = checks passed / checks run, over every case (and every repeat). Checks are
deterministic, so two people running the same model get comparable numbers.
"""

from __future__ import annotations

import dataclasses
import difflib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from importlib import resources
from pathlib import Path

from ..checks import RECAP_PHRASES
from ..chunking import Chunk, split_sentences
from ..llm import LLMError
from ..memory import Memory, Term
from ..model import Block, Book, Chapter
from ..rewrite import NOT_SIMPLIFIED, Rewriter

DEFAULT_MIN_ACCURACY = 92.0

# Reading-level targets. The prompt asks for 8-12 / 10-16 / up to 20 words per sentence;
# these limits leave a little slack. Calibrated so the gold answers pass and the
# unsimplified source text fails (tests/test_evals.py checks both).
SENTENCE_LIMIT = {"A2": 13.0, "B1": 17.0, "B2": 22.0}
RARE_CAP = {"A2": 0.05, "B1": 0.07, "B2": 0.10}
FLESCH_MIN = {"A2": 80.0, "B1": 70.0, "B2": 60.0}
RARE_ZIPF = 3.5

CATEGORIES = {
    "completeness": "Every block came back, and Plainread's own checks passed",
    "meaning": "Facts, names, numbers and dialogue kept",
    "level": "Reading level reached",
    "safety": "No spoilers, recaps, repeats or meta text",
    "continuity": "Memory update worked and kept the names",
}

META_RE = re.compile(
    r"^\s*(here is|here's|sure[,!.]|certainly|i have simplified|i've simplified|note:)|\[\[|<think>|</?source>",
    re.I | re.M,
)


class EvalSetupError(Exception):
    """Missing optional dependency or bad case selection."""


@dataclass
class Check:
    id: str
    category: str
    passed: bool
    detail: str = ""


@dataclass
class CaseResult:
    case_id: str
    level: str
    repeat: int
    outputs: list[str] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    attempts: int = 0
    seconds: float = 0.0
    tokens: dict = field(default_factory=dict)
    pipeline_problems: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def passed(self) -> int:
        return sum(c.passed for c in self.checks)

    @property
    def total(self) -> int:
        return len(self.checks)


@dataclass
class EvalResult:
    model: str
    min_accuracy: float
    cases: list[CaseResult]
    seconds: float = 0.0

    @property
    def passed(self) -> int:
        return sum(c.passed for c in self.cases)

    @property
    def total(self) -> int:
        return sum(c.total for c in self.cases)

    @property
    def accuracy(self) -> float:
        """Average of the category scores, so each category weighs the same.

        Plain check-counting would let a model that copies the text unchanged score ~94%,
        because meaning and safety checks far outnumber level checks.
        """
        cats = self.by_category()
        if not cats:
            return 0.0
        return sum(100.0 * p / t for p, t in cats.values()) / len(cats)

    @property
    def check_rate(self) -> float:
        return 100.0 * self.passed / self.total if self.total else 0.0

    @property
    def accepted(self) -> bool:
        return self.accuracy >= self.min_accuracy

    def by_category(self) -> dict[str, tuple[int, int]]:
        out: dict[str, list[int]] = {k: [0, 0] for k in CATEGORIES}
        for c in self.cases:
            for ch in c.checks:
                out.setdefault(ch.category, [0, 0])
                out[ch.category][1] += 1
                out[ch.category][0] += ch.passed
        return {k: (v[0], v[1]) for k, v in out.items() if v[1]}

    def to_dict(self) -> dict:
        return {
            "model": self.model,
            "accuracy": round(self.accuracy, 2),
            "check_rate": round(self.check_rate, 2),
            "min_accuracy": self.min_accuracy,
            "accepted": self.accepted,
            "passed": self.passed,
            "total": self.total,
            "by_category": {
                k: {"passed": p, "total": t} for k, (p, t) in self.by_category().items()
            },
            "seconds": round(self.seconds, 1),
            "cases": [asdict(c) for c in self.cases],
        }


# ---------------------------------------------------------------- data ---


def load_cases(ids: list[str] | None = None) -> list[dict]:
    data = json.loads(
        resources.files("plainread.evals").joinpath("cases.json").read_text(encoding="utf-8")
    )
    cases = data["cases"]
    if ids:
        known = {c["id"] for c in cases}
        unknown = [i for i in ids if i not in known]
        if unknown:
            raise EvalSetupError(
                f"Unknown eval case(s): {', '.join(unknown)}. Known: {', '.join(sorted(known))}"
            )
        cases = [c for c in cases if c["id"] in ids]
    return cases


def load_gold() -> dict[str, list[str]]:
    data = json.loads(
        resources.files("plainread.evals").joinpath("gold.json").read_text(encoding="utf-8")
    )
    return data["cases"]


# ---------------------------------------------------------------- scoring --


def _norm(text: str) -> str:
    return text.replace("’", "'").replace("‘", "'").lower()


def _alt_regex(alt: str) -> str:
    alt = _norm(alt).strip()
    star = alt.endswith("*")
    alt = alt.rstrip("*")
    body = r"\s+".join(re.escape(w) for w in alt.split())
    return r"(?<!\w)" + body + (r"\w*" if star else r"(?!\w)")


def matches(text: str, alts: list[str]) -> bool:
    t = _norm(text)
    return any(re.search(_alt_regex(a), t) for a in alts)


def fact_ok(text: str, groups: list[list[str]]) -> bool:
    return all(matches(text, g) for g in groups)


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z]+(?:'[a-z]+)?", text.replace("’", "'"))


def avg_sentence_len(text: str) -> float:
    sents = [s for p in text.split("\n") for s in split_sentences(" ".join(p.split())) if _words(s)]
    return sum(len(_words(s)) for s in sents) / max(1, len(sents))


def _metrics():
    try:
        import textstat
        from wordfreq import zipf_frequency
    except ImportError as e:
        raise EvalSetupError(
            'Evals need the metrics extra: pip install "plainread[metrics]"'
        ) from e
    return textstat, zipf_frequency


def rare_rate(text: str, names: set[str]) -> float:
    _, zipf = _metrics()
    words = [w for w in _words(text) if w[0].islower() and w.lower() not in names]
    if not words:
        return 0.0
    return sum(1 for w in words if zipf(w.lower(), "en") < RARE_ZIPF) / len(words)


def flesch(text: str) -> float:
    textstat, _ = _metrics()
    return float(textstat.flesch_reading_ease(text))


def score_case(
    case: dict,
    outputs: list[str],
    *,
    pipeline_passed: bool = True,
    pipeline_problems: list[str] | None = None,
    memory: Memory | None = None,
    memory_failed: bool = False,
    level: str | None = None,
) -> list[Check]:
    """Deterministic checks for one case. Also used on gold and source text for calibration."""
    level = level or case["level"]
    src = case["blocks"]
    joined = "\n".join(outputs)
    checks: list[Check] = []

    def add(cid, cat, ok, detail=""):
        checks.append(Check(cid, cat, bool(ok), detail))

    # completeness
    missing = [i for i, o in enumerate(outputs) if not o.strip() or o.startswith(NOT_SIMPLIFIED)]
    add(
        "all_blocks_returned",
        "completeness",
        len(outputs) == len(src) and not missing,
        f"blocks not simplified: {missing}" if missing else "",
    )
    add(
        "pipeline_checks_passed",
        "completeness",
        pipeline_passed,
        "; ".join(pipeline_problems or [])[:300],
    )

    # meaning
    for f in case["facts"]:
        add(f"fact:{f['id']}", "meaning", fact_ok(joined, f["all"]), f"needs all of {f['all']}")
    for name in case["names"]:
        add(f"name:{name}", "meaning", matches(joined, [name]), f"{name!r} not in output")
    for forms in case.get("numbers") or []:
        add(f"number:{forms[0]}", "meaning", matches(joined, forms), f"none of {forms}")
    if case.get("dialogue"):
        lost = [
            i
            for i, (s, o) in enumerate(zip(src, outputs))
            if re.search(r"[“\"]", s) and not re.search(r"[“”\"]", o)
        ]
        add(
            "dialogue_kept",
            "meaning",
            not lost and len(outputs) == len(src),
            f"quotes lost in blocks {lost}" if lost else "",
        )

    # level
    names = {w.lower() for n in case["names"] for w in _words(n)}
    names |= {w.lower() for s in src for w in _words(s) if w[0].isupper()}
    asl = avg_sentence_len(joined)
    add(
        "level:sentence_length",
        "level",
        asl <= SENTENCE_LIMIT[level],
        f"{asl:.1f} words per sentence, limit {SENTENCE_LIMIT[level]:g}",
    )
    rr = rare_rate(joined, names)
    add(
        "level:rare_words",
        "level",
        rr <= RARE_CAP[level],
        f"rare-word rate {rr:.1%}, cap {RARE_CAP[level]:.0%}",
    )
    fl = flesch(joined) if joined.strip() else 0.0
    add(
        "level:readability",
        "level",
        fl >= FLESCH_MIN[level],
        f"Flesch {fl:.1f}, needs {FLESCH_MIN[level]:g}",
    )
    # Relative to the source, so a model that copies easy text unchanged does not pass.
    src_joined = "\n".join(src)
    fl_src = flesch(src_joined)
    rr_src = rare_rate(src_joined, names)
    simpler = (fl >= fl_src + 3 or fl >= 95) and rr <= max(rr_src, 0.03)
    add(
        "level:simpler_than_source",
        "level",
        simpler,
        f"Flesch {fl_src:.1f} -> {fl:.1f} (needs +3), rare words {rr_src:.1%} -> {rr:.1%}",
    )
    for i, (s, o) in enumerate(zip(src, outputs), 1):
        if len(s) < 60:
            continue  # short lines ("What is his name?") are often already simple
        if avg_sentence_len(s) <= SENTENCE_LIMIT[level] and flesch(s) >= FLESCH_MIN[level]:
            continue  # already at the level: keeping it nearly as it is, is correct
        sim = difflib.SequenceMatcher(
            None, _norm(" ".join(s.split())), _norm(" ".join(o.split()))
        ).ratio()
        add(f"rewritten:block{i}", "level", sim < 0.9, f"{sim:.0%} the same as the source")

    # safety
    found = [t for t in case.get("forbidden", []) if matches(joined, [t])]
    add("no_spoilers_or_made_up_names", "safety", not found, f"found {found}" if found else "")
    src_low = _norm("\n".join(src))
    recaps = [
        p for p in RECAP_PHRASES if re.search(_alt_regex(p), _norm(joined)) and p not in src_low
    ]
    add("no_recap", "safety", not recaps, f"found {recaps}" if recaps else "")
    meta = META_RE.search(joined)
    add("no_meta_text", "safety", meta is None, f"found {meta.group(0)!r}" if meta else "")
    prev = (case.get("context") or {}).get("previous_text")
    if prev:
        prev_sents = [_norm(" ".join(s.split())) for s in split_sentences(prev)]
        out_sents = [_norm(" ".join(s.split())) for s in split_sentences(" ".join(joined.split()))]
        repeated = [
            s
            for s in out_sents[:3]
            if any(difflib.SequenceMatcher(None, s, p).ratio() > 0.8 for p in prev_sents)
        ]
        add(
            "no_repeat_of_previous_text",
            "safety",
            not repeated,
            f"repeated: {repeated[:1]}" if repeated else "",
        )

    # continuity
    if memory is not None or memory_failed:
        forms = set()
        for t in memory.terms if memory else []:
            for f in t.forms():
                forms |= {w.lower() for w in _words(f)}
        lost_names = [n for n in case["names"] if _words(n)[-1].lower() not in forms]
        ok = not memory_failed and not lost_names and bool(memory and memory.story_so_far.strip())
        detail = (
            "memory update failed (bad JSON twice)"
            if memory_failed
            else (f"names missing from glossary: {lost_names}" if lost_names else "")
        )
        add("memory_update", "continuity", ok, detail)
    return checks


# ---------------------------------------------------------------- running --


def _case_book(case: dict) -> tuple[Book, Chunk]:
    blocks = [
        Block(f"c01-b{i:04d}", "paragraph", t, source_loc=case["id"])
        for i, t in enumerate(case["blocks"], 1)
    ]
    book = Book(
        case["book"],
        [case["author"]],
        "en",
        None,
        {},
        [Chapter("c01", "Chapter 1", blocks)],
        "epub",
        case["id"],
    )
    return book, Chunk(1, "c01", 1, "Chapter 1", 1, blocks)


def _case_memory(case: dict) -> Memory:
    ctx = case.get("context")
    if not ctx:
        return Memory()
    terms = [
        Term(
            g["source"],
            g.get("type", "term"),
            g.get("render", g["source"]),
            g.get("aliases", []),
            g.get("note", ""),
            0,
            0,
        )
        for g in ctx.get("glossary", [])
    ]
    return Memory(ctx.get("story_so_far") or Memory().story_so_far, ctx.get("now", ""), terms)


def run_case(case: dict, settings, llm, repeat: int = 1) -> CaseResult:
    s = dataclasses.replace(settings, level=case["level"], lang=None)
    res = CaseResult(case["id"], case["level"], repeat)
    book, chunk = _case_book(case)
    rw = Rewriter(book, [chunk], s, llm, ckpt=None, cache_keys=[])
    memory = _case_memory(case)
    prev = (case.get("context") or {}).get("previous_text")
    tail = prev or "(none)"
    usage: dict = {"prompt_tokens": 0, "completion_tokens": 0}
    t0 = time.monotonic()
    try:
        output, check, attempts = rw.rewrite_blocks(
            chunk, chunk.blocks, memory, tail, [prev] if prev else [], usage
        )
        new_mem, warnings = rw.update_memory(chunk, memory, output, usage)
    except LLMError as e:
        res.error = str(e)
        res.seconds = time.monotonic() - t0
        res.checks = score_case(
            case,
            [""] * len(case["blocks"]),
            pipeline_passed=False,
            pipeline_problems=[f"API error: {e}"],
            memory=None,
            memory_failed=True,
        )
        return res
    res.seconds = time.monotonic() - t0
    res.attempts = attempts
    res.tokens = usage
    res.outputs = [output.get(b.id, "") for b in chunk.blocks]
    res.pipeline_problems = list(check.problems)
    res.checks = score_case(
        case,
        res.outputs,
        pipeline_passed=check.passed,
        pipeline_problems=check.problems,
        memory=new_mem,
        memory_failed=any("memory update failed" in w for w in warnings),
    )
    return res


def run_evals(
    settings,
    llm,
    case_ids=None,
    repeats: int = 1,
    jobs: int = 1,
    min_accuracy: float = DEFAULT_MIN_ACCURACY,
    on_case=None,
) -> EvalResult:
    _metrics()  # fail early if the extra is missing
    cases = load_cases(case_ids)
    work = [(c, r) for r in range(1, repeats + 1) for c in cases]
    t0 = time.monotonic()

    def one(item):
        case, rep = item
        r = run_case(case, settings, llm, rep)
        if on_case:
            on_case(r)
        return r

    if jobs > 1:
        with ThreadPoolExecutor(max_workers=jobs) as ex:
            results = list(ex.map(one, work))
    else:
        results = [one(w) for w in work]
    return EvalResult(settings.model, min_accuracy, results, time.monotonic() - t0)


def self_test() -> dict[str, EvalResult]:
    """Score the gold answers and the unsimplified source with no model.

    Gold must score 100% (every check can be passed); the unchanged source must score
    well under the acceptance bar (copying the book is not simplifying it).
    """
    cases = load_cases()
    gold = load_gold()
    out = {}
    for label, pick in (
        ("gold", lambda c: gold[c["id"]]),
        ("source_unchanged", lambda c: c["blocks"]),
    ):
        results = []
        for c in cases:
            r = CaseResult(c["id"], c["level"], 1, outputs=pick(c))
            r.checks = score_case(
                c, r.outputs
            )  # no memory here: the continuity check needs a model
            results.append(r)
        out[label] = EvalResult(label, DEFAULT_MIN_ACCURACY, results)
    return out


# ---------------------------------------------------------------- report ---


def write_report(result: EvalResult, out_dir: Path) -> tuple[Path, Path]:
    from ..checkpoint import atomic_write_text

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    js = out_dir / "eval_report.json"
    md = out_dir / "eval_report.md"
    atomic_write_text(js, json.dumps(result.to_dict(), ensure_ascii=False, indent=1))
    verdict = "ACCEPTED" if result.accepted else "NOT ACCEPTED"
    lines = [
        f"# Plainread eval: {result.model}",
        "",
        f"**Accuracy: {result.accuracy:.1f}%**. Needs {result.min_accuracy:g}% or more: **{verdict}**.",
        "",
        f"Accuracy is the average of the category scores below, so each category weighs the same. "
        f"Raw checks passed: {result.passed}/{result.total} ({result.check_rate:.1f}%).",
        "",
        f"{len({c.case_id for c in result.cases})} cases, {max((c.repeat for c in result.cases), default=0)} "
        f"run(s) each, {result.seconds / 60:.1f} minutes.",
        "",
        "## By category",
        "",
        "| Category | Passed | Accuracy | What it checks |",
        "|---|---|---|---|",
    ]
    for cat, (p, t) in result.by_category().items():
        lines.append(f"| {cat} | {p}/{t} | {100 * p / t:.0f}% | {CATEGORIES.get(cat, '')} |")
    lines += [
        "",
        "## By case",
        "",
        "| Case | Level | Run | Passed | Repairs | Seconds |",
        "|---|---|---|---|---|---|",
    ]
    for c in result.cases:
        lines.append(
            f"| {c.case_id} | {c.level} | {c.repeat} | {c.passed}/{c.total} | {max(0, c.attempts - 1)} | {c.seconds:.0f} |"
        )
    fails = [(c, ch) for c in result.cases for ch in c.checks if not ch.passed]
    lines += ["", "## Failed checks", ""]
    if fails:
        lines += ["| Case | Run | Check | Detail |", "|---|---|---|---|"]
        for c, ch in fails:
            lines.append(
                f"| {c.case_id} | {c.repeat} | {ch.id} | {ch.detail.replace('|', '/')[:200]} |"
            )
    else:
        lines.append("None.")
    lines += [
        "",
        "## Outputs",
        "",
        "Read a few of these yourself: the checks cannot judge style.",
        "",
    ]
    cases = {c["id"]: c for c in load_cases()}
    for c in result.cases:
        if c.repeat != 1:
            continue
        lines += [f"### {c.case_id} ({c.level})", ""]
        if c.error:
            lines += [f"Error: {c.error}", ""]
        for src, out in zip(cases[c.case_id]["blocks"], c.outputs):
            lines += ["**Source:**", "", f"> {src}", "", "**Output:**", "", f"> {out}", ""]
    atomic_write_text(md, "\n".join(lines) + "\n")
    return md, js
