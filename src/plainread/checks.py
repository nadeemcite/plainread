"""Checks after each chunk rewrite (PLAN section 9)."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from .chunking import split_sentences
from .llm import strip_think

TAG_RE = re.compile(r"^\s*\[\[([A-Za-z0-9_~.-]+)\]\]\s*(.*)$")
META_START = re.compile(
    r"^\s*(here is the rewritten|here'?s the rewritten|here is the simplified|sure[,!.]|certainly[,!.]|"
    r"i have simplified|i've simplified|note:|okay[,!.])",
    re.I,
)
RECAP_PHRASES = [
    "as we saw",
    "as mentioned",
    "as we mentioned",
    "earlier in the story",
    "previously",
    "in the last chapter",
    "to recap",
    "in summary",
]
VERSE_MARK = re.compile(r"^\s*\(VERSE\)\s*\n?", re.I)
NUM_RE = re.compile(r"\b\d[\d,.]*\b")

SCRIPTS = {
    "hi": r"[ऀ-ॿ]",
    "mr": r"[ऀ-ॿ]",
    "ne": r"[ऀ-ॿ]",
    "bn": r"[ঀ-৿]",
    "ur": r"[؀-ۿ]",
    "ar": r"[؀-ۿ]",
    "fa": r"[؀-ۿ]",
    "th": r"[฀-๿]",
    "zh": r"[一-鿿]",
    "ja": r"[぀-ヿ一-鿿]",
    "ko": r"[가-힯]",
    "ru": r"[Ѐ-ӿ]",
    "uk": r"[Ѐ-ӿ]",
    "el": r"[Ͱ-Ͽ]",
    "he": r"[֐-׿]",
    "ta": r"[஀-௿]",
    "te": r"[ఀ-౿]",
}
EN_STOP = {
    "the",
    "and",
    "of",
    "to",
    "was",
    "he",
    "she",
    "it",
    "is",
    "that",
    "with",
    "his",
    "her",
    "said",
}

COMMON_WORDS = {
    "the",
    "a",
    "an",
    "and",
    "but",
    "or",
    "so",
    "then",
    "he",
    "she",
    "it",
    "they",
    "we",
    "i",
    "you",
    "his",
    "her",
    "their",
    "our",
    "my",
    "your",
    "this",
    "that",
    "these",
    "those",
    "there",
    "here",
    "what",
    "when",
    "where",
    "who",
    "why",
    "how",
    "yes",
    "no",
    "not",
    "now",
    "oh",
    "ah",
    "well",
    "mr",
    "mrs",
    "miss",
    "sir",
    "madam",
    "god",
    "lord",
    "christmas",
    "chapter",
    "part",
    "one",
    "two",
    "after",
    "before",
    "because",
    "if",
    "in",
    "on",
    "at",
    "for",
    "with",
    "as",
    "all",
    "some",
    "every",
    "each",
    "many",
    "much",
    "very",
    "just",
    "also",
    "still",
    "again",
    "later",
    "soon",
    "today",
    "tonight",
    "tomorrow",
    "yesterday",
    "monday",
    "sunday",
    "english",
    "london",
    "dear",
}


@dataclass
class SourceBlock:
    id: str
    text: str
    kind: str = "paragraph"


@dataclass
class CheckResult:
    output: dict[str, str]
    problems: list[str] = field(default_factory=list)  # need a repair
    warnings: list[str] = field(default_factory=list)  # logged only
    review: list[str] = field(default_factory=list)  # flag for review, no repair
    stripped: list[str] = field(default_factory=list)  # what was removed by checks

    @property
    def passed(self) -> bool:
        return not self.problems

    def score(self) -> tuple[int, int]:
        """For choosing the best answer: fewer problems, then fewer warnings."""
        return (len(self.problems), len(self.warnings) + len(self.review))


@dataclass
class CheckContext:
    blocks: list[SourceBlock]
    overlap_tail: str = ""
    recent_outputs: list[str] = field(default_factory=list)  # last 3 accepted chunks
    names: list[tuple[str, list[str]]] = field(default_factory=list)  # (source, [render, aliases])
    known_text: str = ""  # glossary + memory text, for the new-entity check
    translating: bool = False
    lang: str | None = None
    ratio_chunk: tuple[float, float] = (0.6, 1.6)
    ratio_block: tuple[float, float] = (0.3, 2.5)
    verse_both: bool = True


def _norm(s: str) -> str:
    return re.sub(r"[^\w\s]", "", s.lower()).strip()


def _norm_ws(s: str) -> str:
    return " ".join(_norm(s).split())


def parse_tagged(reply: str) -> tuple[list[tuple[str, str]], str]:
    """Return ([(id, text)], preamble). Text before the first tag is the preamble."""
    reply = strip_think(reply)
    pairs: list[tuple[str, list[str]]] = []
    pre: list[str] = []
    for line in reply.splitlines():
        m = TAG_RE.match(line)
        if m:
            pairs.append((m.group(1), [m.group(2)] if m.group(2).strip() else []))
        elif pairs:
            pairs[-1][1].append(line)
        else:
            pre.append(line)
    out = []
    for bid, lines in pairs:
        text = "\n".join(lines).strip()
        text = VERSE_MARK.sub("", text).strip()
        out.append((bid, text))
    return out, "\n".join(pre).strip()


def run_checks(reply: str, ctx: CheckContext) -> CheckResult:
    pairs, preamble = parse_tagged(reply)
    expected = [b.id for b in ctx.blocks]
    src = {b.id: b for b in ctx.blocks}
    output: dict[str, str] = {}
    res = CheckResult(output)

    if preamble:
        res.stripped.append(f"preamble: {preamble[:60]}")

    # Tags present, once, in order, no unknown ids.
    seen = [bid for bid, _ in pairs]
    unknown = [b for b in seen if b not in src]
    dupes = sorted({b for b in seen if seen.count(b) > 1})
    missing = [b for b in expected if b not in seen]
    order_ok = [b for b in seen if b in src] == [b for b in expected if b in seen]
    if missing:
        res.problems.append(f"missing tags {', '.join(missing[:8])}")
    if unknown:
        res.problems.append(f"unknown tags {', '.join(unknown[:5])}")
    if dupes:
        res.problems.append(f"repeated tags {', '.join(dupes[:5])}")
    if not order_ok:
        res.problems.append("tags out of order")
    for bid, text in pairs:
        if bid in src and bid not in output:
            output[bid] = text

    # Meta text at the start of a block: strip, then repair if it remains.
    for bid, text in list(output.items()):
        if META_START.match(text):
            lines = text.split("\n", 1)
            rest = lines[1].strip() if len(lines) > 1 else ""
            if rest:
                res.stripped.append(f"meta line in {bid}")
                output[bid] = rest
            if META_START.match(output[bid]) or not rest:
                res.problems.append(f"meta text in {bid}")

    # Not empty.
    empty = [bid for bid in expected if bid in output and not output[bid].strip()]
    if empty:
        res.problems.append(f"empty blocks {', '.join(empty[:5])}")

    # Overlap repeat at the start of the output.
    if ctx.overlap_tail and ctx.overlap_tail != "(none)" and expected and expected[0] in output:
        first_id = next(b for b in expected if b in output)
        tail_sents = [_norm_ws(s) for s in split_sentences(ctx.overlap_tail)]
        sents = split_sentences(output[first_id])
        removed = 0
        while sents:
            s0 = _norm_ws(sents[0])
            if s0 and any(difflib.SequenceMatcher(None, s0, t).ratio() > 0.8 for t in tail_sents):
                res.stripped.append(f"overlap repeat: {sents[0][:60]}")
                sents.pop(0)
                removed += 1
            else:
                break
        if removed:
            output[first_id] = " ".join(sents).strip()
            if removed > 2 or not output[first_id]:
                res.problems.append("repeated the previous text")

    full_src = "\n".join(b.text for b in ctx.blocks)
    src_norm_sents = [_norm_ws(s) for s in split_sentences(" ".join(full_src.split()))]

    # Internal dedupe.
    out_sents = []
    for bid in expected:
        if bid in output:
            out_sents += split_sentences(" ".join(output[bid].split()))
    counts: dict[str, int] = {}
    for s in out_sents:
        n = _norm_ws(s)
        if len(n.split()) >= 8:
            counts[n] = counts.get(n, 0) + 1
    for n, c in counts.items():
        if c > 1 and src_norm_sents.count(n) < c:
            res.problems.append(f"sentence repeated inside the chunk: {n[:50]}")
            break

    # Cross-chunk dedupe: strip and log.
    recent = set()
    for prev in ctx.recent_outputs:
        for s in split_sentences(" ".join(prev.split())):
            n = _norm_ws(s)
            if len(n.split()) >= 10:
                recent.add(n)
    if recent:
        for bid in expected:
            if bid not in output:
                continue
            sents = split_sentences(" ".join(output[bid].split()))
            keep = []
            for s in sents:
                n = _norm_ws(s)
                if n in recent and n not in src_norm_sents:
                    res.stripped.append(f"cross-chunk repeat in {bid}: {s[:50]}")
                    res.warnings.append(f"cross-chunk repeat stripped in {bid}")
                    continue
                keep.append(s)
            if len(keep) != len(sents):
                output[bid] = " ".join(keep)

    # Recap phrases not in the source.
    src_low = full_src.lower()
    all_out = "\n".join(output.values())
    out_low = all_out.lower()
    for ph in RECAP_PHRASES:
        if re.search(r"\b" + re.escape(ph) + r"\b", out_low) and ph not in src_low:
            res.problems.append(f'recap phrase "{ph}"')

    # Length ratio.
    lo, hi = ctx.ratio_chunk
    src_len = sum(
        len(b.text) * (2 if b.kind == "verse" and ctx.verse_both else 1) for b in ctx.blocks
    )
    out_len = sum(len(output.get(b.id, "")) for b in ctx.blocks)
    if src_len >= 200 and not missing:
        r = out_len / src_len
        if r < lo or r > hi:
            res.problems.append(f"length ratio {r:.2f} outside {lo}-{hi}")
    blo, bhi = ctx.ratio_block
    for b in ctx.blocks:
        if b.id not in output or len(b.text) < 80 or b.kind == "verse":
            continue
        r = len(output[b.id]) / len(b.text)
        if r < blo or r > bhi:
            res.problems.append(f"block {b.id} length ratio {r:.2f}")

    # Names kept, per block.
    for b in ctx.blocks:
        if b.id not in output:
            continue
        o = output[b.id]
        for source, forms in ctx.names:
            all_forms = [source, *forms]
            if any(_has(b.text, f) for f in all_forms) and not any(_has(o, f) for f in all_forms):
                res.problems.append(f'name "{source}" missing in {b.id}')

    # Numbers kept (warning only).
    if not ctx.translating:
        src_nums = set(NUM_RE.findall(full_src))
        out_nums = set(NUM_RE.findall(all_out))
        lost = sorted(n.strip(".,") for n in src_nums - out_nums if n.strip(".,"))
        if lost:
            res.warnings.append(f"numbers not found in output: {', '.join(lost[:6])}")

    # New named entities (warning, review if > 3).
    if not ctx.translating:
        known = (full_src + "\n" + ctx.known_text).lower()
        new = set()
        # Skip sentence starts: after . ! ? : ;, at a line start, or right after an
        # opening quote or dash ("“Maybe it is…" starts a spoken sentence).
        sentence_start = r"(?<![.!?:;“\"‘—–’”']\s)(?<!^)(?<!\n)(?<![“\"‘(—–-])"
        for m in re.finditer(sentence_start + r"\b([A-Z][a-z]{2,})\b", all_out):
            w = m.group(1)
            if w.lower() not in known and w.lower() not in COMMON_WORDS:
                new.add(w)
        if new:
            res.warnings.append(f"new names in output: {', '.join(sorted(new)[:6])}")
            if len(new) > 3:
                res.review.append("more than 3 new names in output")

    # Language (translation mode).
    if ctx.translating and ctx.lang and all_out.strip():
        if not language_ok(all_out, ctx.lang):
            res.problems.append(f"output is not in the target language ({ctx.lang})")

    return res


# Common Hindi grammar words as they are typed in Roman letters. "the" is left out
# on purpose, and so are "to" and "use" (they are also English).
HINGLISH_MARKERS = {
    "hai", "hain", "tha", "thi", "thay", "ka", "ki", "ke", "ko", "se", "mein", "main",
    "aur", "nahi", "nahin", "bhi", "ek", "yeh", "ye", "woh", "wo", "vo", "par", "pe",
    "jo", "kya", "kuch", "sab", "uska", "uski", "uske", "unka", "unki", "unke", "apne",
    "apni", "apna", "hua", "hui", "hue", "gaya", "gayi", "gaye", "diya", "liya", "kar",
    "karke", "raha", "rahi", "rahe", "tak", "bahut", "lekin", "magar", "toh", "hi",
    "ne", "usne", "unhone", "isse", "jab", "tab", "phir", "koi", "kisi",
}  # fmt: skip


def hinglish_ok(text: str) -> bool:
    """Hindi in Roman letters: mostly Latin script, with enough Hindi grammar words."""
    letters = [c for c in text if c.isalpha()]
    deva = len(re.findall(SCRIPTS["hi"], text))
    if not letters or deva / len(letters) > 0.2:
        return False
    words = re.findall(r"[a-zA-Z]+", text.lower())
    if not words:
        return False
    hindi = sum(1 for w in words if w in HINGLISH_MARKERS)
    return hindi / len(words) >= 0.12


def _has(text: str, form: str) -> bool:
    return (
        bool(form) and re.search(r"(?<!\w)" + re.escape(form) + r"(?!\w)", text, re.I) is not None
    )


def language_ok(text: str, lang: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    if lang == "hi-latn":
        return hinglish_ok(text)
    script = SCRIPTS.get(lang)
    if script:
        n = len(re.findall(script, text))
        return n / len(letters) >= 0.5
    words = re.findall(r"[a-zA-Z]+", text.lower())
    if not words:
        return True
    en = sum(1 for w in words if w in EN_STOP)
    return en / len(words) < 0.12
