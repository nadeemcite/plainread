"""Model acceptance evals: run fixed public-domain passages through the real pipeline and score them.

Accuracy is the average of the category scores (see EvalResult.accuracy). Checks are
deterministic, so two people running the same model get comparable numbers.

Case kinds (the "kind" field in cases.json):
  simplify    one chunk rewritten in plain English (the default)
  translate   one chunk translated into simple <lang>; facts are written in that language
  verse       a chunk with poems, run with --verse both (lines kept, plus a plain meaning)
  continuity  several chunks in a row through the real run loop: memory, overlap, spoilers

A translate case with "keep_terms": true runs in "Keep key terms" mode. Its "key_terms"
lists English words (alternatives per group); at least "min_kept" groups must appear
in the output. A full translation case may list "translate_terms" instead: at most
"max_english" of them may be left in English.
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

from ..checks import RECAP_PHRASES, language_ok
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
# Translations: Flesch and the English word list do not apply. Sentences in Spanish,
# French or Hindi take a few more words than the same sentence in English.
TRANSLATION_SENTENCE_FACTOR = 1.3
VERSE_NOTE_RE = re.compile(r"in simple words\s*:\s*\S", re.I)

CATEGORIES = {
    "completeness": "Every block came back, and Plainread's own checks passed",
    "meaning": "Facts, names, numbers and dialogue kept",
    "level": "Reading level reached",
    "safety": "No spoilers, recaps, repeats or meta text",
    "continuity": "Memory, names and story carried from chunk to chunk",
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
    for c in cases:
        if c.get("chunks"):  # continuity cases: blocks are the chunks in order
            c["blocks"] = [b for ch in c["chunks"] for b in ch]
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
    # The Hindi nukta (क़ / क) is written both ways; treat them the same.
    return text.replace("’", "'").replace("‘", "'").replace("\u093c", "").lower()


# Scripts written without spaces between words: match anywhere, not at word edges.
NO_SPACE_SCRIPT = re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u4e00-\u9fff]")
NO_SPACE_LANGS = {"th", "zh", "ja"}


def _alt_regex(alt: str) -> str:
    alt = _norm(alt).strip()
    star = alt.endswith("*")
    alt = alt.rstrip("*")
    body = r"\s+".join(re.escape(w) for w in alt.split())
    if NO_SPACE_SCRIPT.search(alt):
        return body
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


def _is_translation(case: dict) -> bool:
    return bool(case.get("lang")) and case["lang"] != "en"


def _verse_lines(case: dict) -> set[str]:
    kinds = case.get("kinds") or []
    return {
        _norm(" ".join(ln.split()))
        for t, k in zip(case["blocks"], kinds)
        if k == "verse"
        for ln in t.splitlines()
        if ln.strip()
    }


def _prose(case: dict, text: str) -> str:
    """Text without the original poem lines (kept on purpose in verse mode)."""
    verse = _verse_lines(case)
    if not verse:
        return text
    keep = [ln for ln in text.splitlines() if _norm(" ".join(ln.split())) not in verse]
    return re.sub(r"in simple words\s*:", "", "\n".join(keep), flags=re.I)


def _any_sentences(text: str) -> list[str]:
    """Sentence split for any language (adds the Hindi full stop)."""
    parts = re.split(r"(?<=[.!?।؟。])[\"”»’]*\s+", " ".join(text.split()))
    return [p for p in parts if re.search(r"\w", p)]


def any_avg_sentence_len(text: str) -> float:
    sents = [s for p in text.split("\n") for s in _any_sentences(p)]
    return sum(len(re.findall(r"\S*\w\S*", s)) for s in sents) / max(1, len(sents))


def _chunk_spans(case: dict) -> list[tuple[int, int]]:
    spans, start = [], 0
    for ch in case.get("chunks") or []:
        spans.append((start, start + len(ch)))
        start += len(ch)
    return spans


def _first_sents(text: str, n: int) -> list[str]:
    return [_norm(" ".join(s.split())) for s in split_sentences(" ".join(text.split()))[:n]]


def _last_sents(text: str, n: int) -> list[str]:
    return [_norm(" ".join(s.split())) for s in split_sentences(" ".join(text.split()))[-n:]]


def score_case(
    case: dict,
    outputs: list[str],
    *,
    pipeline_passed: bool = True,
    pipeline_problems: list[str] | None = None,
    memory: Memory | None = None,
    memory_failed: bool = False,
    level: str | None = None,
    memories: list[Memory] | None = None,
) -> list[Check]:
    """Deterministic checks for one case. Also used on gold and source text for calibration.

    memory: the memory after the last chunk. memories: one per chunk (continuity cases).
    """
    level = level or case["level"]
    src = case["blocks"]
    kinds = case.get("kinds") or ["paragraph"] * len(src)
    translating = _is_translation(case)
    joined = "\n".join(outputs)
    prose = _prose(case, joined)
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
    name_forms = case.get("name_forms") or {}
    for name in case["names"]:
        forms = name_forms.get(name, [name])
        add(f"name:{name}", "meaning", matches(joined, forms), f"none of {forms} in output")
    for forms in case.get("numbers") or []:
        add(f"number:{forms[0]}", "meaning", matches(joined, forms), f"none of {forms}")
    if case.get("dialogue"):
        skip = set(case.get("not_dialogue") or [])  # 1-based blocks whose quotes are not speech
        lost = [
            i
            for i, (s, o) in enumerate(zip(src, outputs), 1)
            if i not in skip
            and re.search(r"[“\"]", s)
            and not re.search(r"[“”\"«»„]|^\s*[—–]", o, re.M)
        ]
        add(
            "dialogue_kept",
            "meaning",
            not lost and len(outputs) == len(src),
            f"quotes lost in blocks {lost}" if lost else "",
        )
    for i, (s, o, k) in enumerate(zip(src, outputs, kinds), 1):
        if k != "verse":
            continue
        out_lines = {_norm(" ".join(ln.split())) for ln in o.splitlines()}
        lost_lines = [
            ln.strip()
            for ln in s.splitlines()
            if ln.strip() and _norm(" ".join(ln.split())) not in out_lines
        ]
        add(
            f"verse:lines_kept:block{i}",
            "meaning",
            not lost_lines,
            f"changed or lost: {lost_lines[:2]}" if lost_lines else "",
        )
        add(
            f"verse:plain_meaning:block{i}",
            "level",
            VERSE_NOTE_RE.search(o) is not None,
            "no 'In simple words:' line after the poem",
        )

    # level
    if translating:
        lang = case["lang"]
        if lang not in NO_SPACE_LANGS:  # no spaces between words: words cannot be counted
            limit = SENTENCE_LIMIT[level] * TRANSLATION_SENTENCE_FACTOR
            asl = any_avg_sentence_len(prose)
            add(
                "level:sentence_length",
                "level",
                asl <= limit,
                f"{asl:.1f} words per sentence, limit {limit:g}",
            )
        if case.get("keep_terms"):
            groups = case.get("key_terms") or []
            kept = [g[0] for g in groups if matches(joined, g)]
            need = case.get("min_kept", 2)
            add(
                "keep_terms:key_terms_in_english",
                "level",
                len(kept) >= need,
                f"kept {kept}, needs {need} of {[g[0] for g in groups]}",
            )
        elif case.get("translate_terms"):
            left = [g[0] for g in case["translate_terms"] if matches(joined, g)]
            cap = case.get("max_english", 0)
            add(
                "full_translation:terms_translated",
                "level",
                len(left) <= cap,
                f"left in English: {left}, allowed {cap}",
            )
        add(
            "translated:language",
            "level",
            bool(prose.strip()) and language_ok(prose, lang),
            f"output is not mostly {lang}",
        )
        for i, o in enumerate(outputs, 1):
            if len(src[i - 1]) >= 60:
                add(
                    f"translated:block{i}",
                    "level",
                    bool(o.strip()) and language_ok(o, lang),
                    f"block {i} is not in {lang}",
                )
    else:
        names = {w.lower() for n in case["names"] for w in _words(n)}
        names |= {w.lower() for s in src for w in _words(s) if w[0].isupper()}
        asl = avg_sentence_len(prose)
        add(
            "level:sentence_length",
            "level",
            asl <= SENTENCE_LIMIT[level],
            f"{asl:.1f} words per sentence, limit {SENTENCE_LIMIT[level]:g}",
        )
        rr = rare_rate(prose, names)
        add(
            "level:rare_words",
            "level",
            rr <= RARE_CAP[level],
            f"rare-word rate {rr:.1%}, cap {RARE_CAP[level]:.0%}",
        )
        fl = flesch(prose) if prose.strip() else 0.0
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
        for i, (s, o, k) in enumerate(zip(src, outputs, kinds), 1):
            if len(s) < 60 or k == "verse":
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
    spans = _chunk_spans(case)
    if len(spans) > 1 and len(outputs) == len(src):
        # The overlap tail is "already written, do not repeat": a chunk must not start
        # by saying again what the chunk before it ended with.
        for k in range(1, len(spans)):
            before = "\n".join(outputs[spans[k - 1][0] : spans[k - 1][1]])
            after = "\n".join(outputs[spans[k][0] : spans[k][1]])
            tail, head = _last_sents(before, 3), _first_sents(after, 3)
            rep = [
                h
                for h in head
                if any(difflib.SequenceMatcher(None, h, t).ratio() > 0.8 for t in tail)
            ]
            add(
                f"continuity:no_repeat_at_edge{k}",
                "continuity",
                not rep,
                f"chunk {k + 1} repeats: {rep[:1]}" if rep else "",
            )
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
        if memory is not None and case.get("story_facts"):
            story = f"{memory.story_so_far}\n{memory.now}"
            for f in case["story_facts"]:
                add(
                    f"continuity:story:{f['id']}",
                    "continuity",
                    fact_ok(story, f["all"]),
                    f"story so far lacks {f['all']}",
                )
        if memory is not None and spans:
            mem_text = "\n".join(
                [memory.story_so_far, memory.now]
                + [" ".join(t.forms() + [t.render, t.note]) for t in memory.terms]
            )
            leak = [t for t in case.get("forbidden", []) if matches(mem_text, [t])]
            add(
                "continuity:no_spoilers_in_memory",
                "continuity",
                not leak,
                f"memory mentions {leak}" if leak else "",
            )
    if memories is not None and spans:
        # A name may never get a second spelling once chosen.
        seen: dict[str, str] = {}
        changed = []
        for m in memories:
            for t in m.terms:
                key = t.source.lower()
                if key in seen and seen[key] != t.render:
                    changed.append(f"{t.source}: {seen[key]!r} -> {t.render!r}")
                seen.setdefault(key, t.render)
        add(
            "continuity:renders_stable",
            "continuity",
            not changed,
            "; ".join(changed[:3]),
        )
    return checks


# ---------------------------------------------------------------- running --


class _NoCheckpoint:
    """The evals keep nothing on disk between runs."""

    def write_chunk(self, record) -> None:
        pass


def _case_book(case: dict) -> tuple[Book, list[Chunk]]:
    kinds = case.get("kinds") or ["paragraph"] * len(case["blocks"])
    blocks = [
        Block(f"c01-b{i:04d}", kind, t, source_loc=case["id"])
        for i, (t, kind) in enumerate(zip(case["blocks"], kinds), 1)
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
    sizes = [len(c) for c in case["chunks"]] if case.get("chunks") else [len(blocks)]
    chunks, start = [], 0
    for n, size in enumerate(sizes, 1):
        chunks.append(Chunk(n, "c01", 1, "Chapter 1", n, blocks[start : start + size]))
        start += size
    return book, chunks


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
    s = dataclasses.replace(
        settings,
        level=case["level"],
        lang=case.get("lang") if _is_translation(case) else None,
        keep_terms=bool(case.get("keep_terms")) and _is_translation(case),
        verse=case.get("verse_mode", "both" if case.get("kinds") else settings.verse),
    )
    res = CaseResult(case["id"], case["level"], repeat)
    book, chunks = _case_book(case)
    memory = _case_memory(case)
    usage: dict = {"prompt_tokens": 0, "completion_tokens": 0}
    t0 = time.monotonic()
    memories: list[Memory] | None = None
    try:
        if len(chunks) > 1:
            # Several chunks: the real run loop (overlap tail, recent text, memory chain).
            rw = Rewriter(book, chunks, s, llm, ckpt=_NoCheckpoint(), cache_keys=[""] * len(chunks))
            run = rw.run(memory=memory)
            output = run.outputs
            problems = [p for r in run.records for p in r["checks"]["problems"]]
            passed = all(r["checks"]["passed"] for r in run.records)
            warnings = [w for r in run.records for w in r["checks"]["warnings"]]
            memories = [Memory.from_dict(r["memory_after"]) for r in run.records]
            new_mem = memories[-1]
            attempts = sum(r["attempts"] for r in run.records)
            for r in run.records:
                for k in ("prompt_tokens", "completion_tokens"):
                    usage[k] += r["usage"].get(k) or 0
        else:
            chunk = chunks[0]
            rw = Rewriter(book, chunks, s, llm, ckpt=None, cache_keys=[])
            prev = (case.get("context") or {}).get("previous_text")
            output, check, attempts = rw.rewrite_blocks(
                chunk, chunk.blocks, memory, prev or "(none)", [prev] if prev else [], usage
            )
            new_mem, warnings = rw.update_memory(chunk, memory, output, usage)
            problems, passed = list(check.problems), check.passed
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
    res.outputs = [output.get(b.id, "") for ch in chunks for b in ch.blocks]
    res.pipeline_problems = problems
    res.checks = score_case(
        case,
        res.outputs,
        pipeline_passed=passed,
        pipeline_problems=problems,
        memory=new_mem,
        memory_failed=any("memory update failed" in w for w in warnings),
        memories=memories,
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
