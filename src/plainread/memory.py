"""StoryMemory (story so far + now), Glossary, overlap tail. Backward context only."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from .chunking import split_sentences
from .tokens import estimate_tokens

STORY_WORD_CAP = 300  # prompt asks for < 250; hard cap leaves some slack
NOTE_WORD_CAP = 30
START_STORY = "This is the start of the book."


@dataclass
class Term:
    source: str
    type: str = "term"  # character | place | thing | term
    render: str = ""
    aliases: list[str] = field(default_factory=list)
    note: str = ""
    first_seen_chunk: int = 0
    last_seen_chunk: int = 0

    def forms(self) -> list[str]:
        return [f for f in [self.source, *self.aliases] if f]


@dataclass
class Memory:
    story_so_far: str = START_STORY
    now: str = ""
    terms: list[Term] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "story_so_far": self.story_so_far,
            "now": self.now,
            "glossary": {"terms": [asdict(t) for t in self.terms]},
        }

    @classmethod
    def from_dict(cls, d: dict) -> Memory:
        terms = [Term(**t) for t in d.get("glossary", {}).get("terms", [])]
        return cls(d.get("story_so_far", START_STORY), d.get("now", ""), terms)

    def find(self, source: str) -> Term | None:
        key = source.strip().lower()
        for t in self.terms:
            if t.source.lower() == key or key in (a.lower() for a in t.aliases):
                return t
        return None


def _contains(text: str, form: str) -> bool:
    if not form:
        return False
    return re.search(r"(?<!\w)" + re.escape(form) + r"(?!\w)", text, re.I) is not None


def relevant_terms(memory: Memory, chunk_text: str, recent: int = 10) -> list[Term]:
    present = [t for t in memory.terms if any(_contains(chunk_text, f) for f in t.forms())]
    rest = [t for t in memory.terms if t not in present]
    rest.sort(key=lambda t: t.last_seen_chunk, reverse=True)
    # present first, characters/places before terms, then most recent
    present.sort(key=lambda t: (t.type not in ("character", "place"), -t.last_seen_chunk))
    return present + rest[:recent]


def glossary_line(t: Term) -> str:
    note = f" {t.note.rstrip('.')}." if t.note else ""
    if t.type in ("character", "place"):
        aka = f" (also: {', '.join(t.aliases)})" if t.aliases else ""
        return f'- {t.source} ({t.type}): keep as "{t.render or t.source}"{aka}.{note}'
    return f'- {t.source} ({t.type}): use "{t.render or t.source}".{note}'


def glossary_lines(terms: list[Term], budget_tokens: int) -> str:
    lines: list[str] = []
    used = 0
    for t in terms:
        line = glossary_line(t)
        cost = estimate_tokens(line) + 1
        if used + cost > budget_tokens:
            break
        lines.append(line)
        used += cost
    return "\n".join(lines) if lines else "(empty)"


def trim_words(text: str, cap: int) -> str:
    words = text.split()
    if len(words) <= cap:
        return text.strip()
    return " ".join(words[:cap]).rstrip(",;:") + "..."


def shorten_story(story: str, budget_tokens: int) -> str:
    """Keep the latest events: drop the oldest sentences first."""
    if estimate_tokens(story) <= budget_tokens:
        return story
    sents = split_sentences(story)
    while len(sents) > 1 and estimate_tokens(" ".join(sents)) > budget_tokens:
        sents.pop(0)
    out = " ".join(sents)
    while estimate_tokens(out) > budget_tokens and " " in out:
        out = out.split(" ", 1)[1]
    return out


def overlap_tail(prev_output: str | None, sentences: int = 3, budget_tokens: int = 150) -> str:
    if not prev_output:
        return "(none)"
    sents = split_sentences(" ".join(prev_output.split()))
    tail = sents[-sentences:]
    while len(tail) > 1 and estimate_tokens(" ".join(tail)) > budget_tokens:
        tail.pop(0)
    out = " ".join(tail)
    if estimate_tokens(out) > budget_tokens:
        # one very long sentence: keep its end
        out = out[-int(budget_tokens * 3.2) :]
        out = out.split(" ", 1)[-1]
    return out


# ---- memory update parsing and merging ----


def extract_json(reply: str) -> dict | None:
    reply = (reply or "").strip()
    reply = re.sub(r"^```(?:json)?\s*|\s*```$", "", reply)
    try:
        val = json.loads(reply)
        return val if isinstance(val, dict) else None
    except json.JSONDecodeError:
        pass
    start = reply.find("{")
    while start >= 0:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(reply)):
            ch = reply[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        val = json.loads(reply[start : i + 1])
                        if isinstance(val, dict):
                            return val
                    except json.JSONDecodeError:
                        break
                    break
        start = reply.find("{", start + 1)
    return None


def valid_update(d: dict | None) -> bool:
    return bool(d) and isinstance(d.get("story_so_far"), str) and d["story_so_far"].strip() != ""


def merge_update(
    memory: Memory, update: dict, chunk_index: int, translating: bool = False
) -> Memory:
    """Rules: never overwrite render, add aliases, cap notes, drop empty source."""
    new = Memory(
        story_so_far=trim_words(
            str(update.get("story_so_far") or memory.story_so_far), STORY_WORD_CAP
        ),
        now=trim_words(str(update.get("now") or memory.now), 40),
        terms=[Term(**asdict(t)) for t in memory.terms],
    )
    for raw in update.get("new_terms") or []:
        if not isinstance(raw, dict):
            continue
        source = " ".join(str(raw.get("source") or "").split())
        if not source:
            continue
        aliases = [" ".join(str(a).split()) for a in raw.get("aliases") or [] if str(a).strip()]
        existing = new.find(source)
        if existing is None:
            for a in aliases:
                existing = new.find(a)
                if existing:
                    break
        if existing is not None:
            for a in [source, *aliases]:
                if a.lower() != existing.source.lower() and a.lower() not in (
                    x.lower() for x in existing.aliases
                ):
                    existing.aliases.append(a)
            existing.last_seen_chunk = chunk_index
            continue
        typ = str(raw.get("type") or "term").lower()
        if typ not in ("character", "place", "thing", "term"):
            typ = "term"
        render = " ".join(str(raw.get("render") or "").split())
        if typ in ("character", "place") and not translating:
            render = source  # names are never changed in English mode
        new.terms.append(
            Term(
                source=source,
                type=typ,
                render=render or source,
                aliases=[a for a in aliases if a.lower() != source.lower()],
                note=trim_words(str(raw.get("note") or ""), NOTE_WORD_CAP),
                first_seen_chunk=chunk_index,
                last_seen_chunk=chunk_index,
            )
        )
    for raw in update.get("updated_notes") or []:
        if not isinstance(raw, dict):
            continue
        t = new.find(str(raw.get("source") or ""))
        if t and raw.get("note"):
            t.note = trim_words(str(raw["note"]), NOTE_WORD_CAP)
            t.last_seen_chunk = chunk_index
    return new


def touch_terms(memory: Memory, text: str, chunk_index: int) -> None:
    for t in memory.terms:
        if any(_contains(text, f) for f in t.forms()):
            t.last_seen_chunk = chunk_index


CAP_WORD = re.compile(r"(?<![.!?“\"]\s)(?<!^)\b([A-Z][a-z]{2,}(?:\s[A-Z][a-z]{2,})?)\b")
COMMON_CAPS = {
    "The",
    "And",
    "But",
    "His",
    "Her",
    "She",
    "They",
    "Then",
    "There",
    "This",
    "That",
    "What",
    "When",
    "Where",
    "Who",
    "Why",
    "How",
    "Yes",
    "Not",
    "Now",
    "Christmas",
    "God",
    "Sir",
    "Madam",
    "Mrs",
    "Mister",
    "Chapter",
    "Stave",
    "Part",
    "Oh",
}


def fallback_names(memory: Memory, source_text: str, chunk_index: int) -> Memory:
    """Bad JSON twice: keep old memory, add capitalised words seen 2+ times mid-sentence."""
    new = Memory(memory.story_so_far, memory.now, [Term(**asdict(t)) for t in memory.terms])
    counts: dict[str, int] = {}
    for m in CAP_WORD.finditer(source_text):
        counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    for name, n in counts.items():
        if n >= 2 and name not in COMMON_CAPS and new.find(name) is None:
            # "thing", not "character": a guess must not trigger the names-kept repair.
            new.terms.append(Term(name, "thing", name, [], "", chunk_index, chunk_index))
    return new
