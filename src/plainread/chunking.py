"""Book -> list[Chunk]. Chapter and paragraph aware; never crosses a chapter."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .model import Block, Book
from .tokens import estimate_tokens

PART_SEP = "~"  # oversize paragraph parts: c03-b0042~1, c03-b0042~2

ABBREVIATIONS = {
    "mr",
    "mrs",
    "ms",
    "dr",
    "st",
    "sr",
    "jr",
    "prof",
    "rev",
    "gen",
    "capt",
    "col",
    "lt",
    "sgt",
    "hon",
    "mt",
    "ft",
    "no",
    "vol",
    "vs",
    "etc",
    "esq",
    "messrs",
    "mme",
    "mlle",
    "co",
    "inc",
    "ltd",
    "jan",
    "feb",
    "mar",
    "apr",
    "jun",
    "jul",
    "aug",
    "sep",
    "sept",
    "oct",
    "nov",
    "dec",
    "fig",
    "cf",
    "approx",
    "dept",
    "ave",
}
MULTI_DOT_ABBR = re.compile(r"(?:\b[a-z]\.){2,}$", re.I)  # e.g. i.e. a.m.
OPEN_QUOTES = "“‘\"'([«"
CLOSE_QUOTES = "”’\"')]»"
_BOUNDARY = re.compile(r"[.?!…]+[”’\"')\]»]*(?=\s+)")


def _is_abbrev(text_before: str) -> bool:
    """text_before ends with the period candidate (without it)."""
    m = re.search(r"([A-Za-z.]+)$", text_before)
    if not m:
        return False
    word = m.group(1)
    if MULTI_DOT_ABBR.search(word + "."):
        return True
    w = word.rstrip(".").split(".")[-1].lower()
    if w in ABBREVIATIONS:
        return True
    # Initials: a single capital letter, e.g. "J. R. Tolkien"
    return len(word) == 1 and word.isupper()


def split_sentences(text: str) -> list[str]:
    sents: list[str] = []
    start = 0
    for m in _BOUNDARY.finditer(text):
        end = m.end()
        punct = m.group(0)
        rest = text[end:].lstrip()
        if not rest:
            break
        if (
            punct.startswith(".")
            and len(punct.rstrip(CLOSE_QUOTES)) == 1
            and _is_abbrev(text[start : m.start()])
        ):
            continue
        nxt = rest[0]
        if not (nxt.isupper() or nxt in OPEN_QUOTES or nxt.isdigit()):
            continue
        sents.append(text[start:end].strip())
        start = end
    tail = text[start:].strip()
    if tail:
        sents.append(tail)
    return sents


def _quote_depth_after(sentences: list[str]) -> list[bool]:
    """For each sentence end, True if we are outside quotes there."""
    out = []
    depth = 0
    straight = 0
    for s in sentences:
        depth += s.count("“") - s.count("”")
        straight += s.count('"')
        out.append(depth <= 0 and straight % 2 == 0)
    return out


def split_oversize(block: Block, max_tokens: int) -> list[Block]:
    sents = split_sentences(block.text)
    if len(sents) <= 1:
        return [block]
    outside = _quote_depth_after(sents)
    parts: list[list[str]] = []
    cur: list[str] = []
    last_safe = -1  # index in cur after which a cut is outside quotes
    for s, safe in zip(sents, outside):
        trial = " ".join(cur + [s])
        if cur and estimate_tokens(trial) > max_tokens:
            if 0 <= last_safe < len(cur) - 1:
                parts.append(cur[: last_safe + 1])
                cur = cur[last_safe + 1 :]
            else:
                parts.append(cur)
                cur = []
            last_safe = -1
        cur.append(s)
        if safe:
            last_safe = len(cur) - 1
    if cur:
        parts.append(cur)
    return [
        block.copy(id=f"{block.id}{PART_SEP}{i}", text=" ".join(p)) for i, p in enumerate(parts, 1)
    ]


def base_id(block_id: str) -> str:
    return block_id.split(PART_SEP)[0]


@dataclass
class Chunk:
    index: int  # 1-based, book order
    chapter_id: str
    chapter_index: int  # 1-based
    chapter_title: str
    chunk_in_chapter: int  # 1-based
    blocks: list[Block] = field(default_factory=list)

    @property
    def block_ids(self) -> list[str]:
        return [b.id for b in self.blocks]

    @property
    def tokens(self) -> int:
        return sum(estimate_tokens(b.text) for b in self.blocks)

    @property
    def source_text(self) -> str:
        return "\n\n".join(b.text for b in self.blocks)

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "chapter_id": self.chapter_id,
            "chapter_index": self.chapter_index,
            "chapter_title": self.chapter_title,
            "chunk_in_chapter": self.chunk_in_chapter,
            "block_ids": self.block_ids,
            "tokens": self.tokens,
        }

    @classmethod
    def from_dict(cls, d: dict, blocks: list[Block]) -> Chunk:
        return cls(
            d["index"],
            d["chapter_id"],
            d["chapter_index"],
            d["chapter_title"],
            d["chunk_in_chapter"],
            blocks,
        )


def chunk_blocks_for(block: Block, verse_mode: str) -> bool:
    """Is this block sent to the model?"""
    if not block.rewrite or not block.text.strip():
        return False
    if block.kind == "verse" and verse_mode == "keep":
        return False
    return True


def make_chunks(book: Book, max_tokens: int = 1500, verse_mode: str = "both") -> list[Chunk]:
    chunks: list[Chunk] = []
    for ci, ch in enumerate(book.chapters, 1):
        units: list[Block] = []
        for b in ch.blocks:
            if not chunk_blocks_for(b, verse_mode):
                continue
            if estimate_tokens(b.text) > max_tokens:
                units.extend(split_oversize(b, max_tokens))
            else:
                units.append(b)
        if not units:
            continue
        groups: list[list[Block]] = []
        cur: list[Block] = []
        cur_tok = 0
        for u in units:
            t = estimate_tokens(u.text)
            if cur and cur_tok + t > max_tokens:
                # Headings at the end of a chunk go with the text that follows them.
                carry: list[Block] = []
                while cur and cur[-1].kind == "heading" and len(cur) > 1:
                    carry.insert(0, cur.pop())
                groups.append(cur)
                cur = carry
                cur_tok = sum(estimate_tokens(x.text) for x in cur)
            cur.append(u)
            cur_tok += t
        if cur:
            groups.append(cur)
        # Small last chunk (< 25% of max) merges into the one before it.
        if len(groups) > 1 and sum(estimate_tokens(x.text) for x in groups[-1]) < 0.25 * max_tokens:
            last = groups.pop()
            groups[-1].extend(last)
        for gi, g in enumerate(groups, 1):
            chunks.append(Chunk(len(chunks) + 1, ch.id, ci, ch.title, gi, g))
    return chunks


def chunks_plan(chunks: list[Chunk]) -> list[dict]:
    return [c.to_dict() for c in chunks]


def preview_markdown(book: Book, chunks: list[Chunk], n: int = 3) -> str:
    lines = [
        f"# Chunk preview: {book.title}",
        "",
        f"{len(chunks)} chunks in total. First {min(n, len(chunks))} shown.",
        "",
    ]
    for c in chunks[:n]:
        lines.append(
            f'=============== CHUNK {c.index} | chapter {c.chapter_index} "{c.chapter_title}" '
            f"part {c.chunk_in_chapter} | ~{c.tokens} tokens | {len(c.blocks)} blocks ==============="
        )
        lines.append("")
        for b in c.blocks:
            lines.append(f"[[{b.id}]] ({b.kind})")
            lines.append(b.text)
            lines.append("")
        lines.append(f"=============== END CHUNK {c.index} ===============")
        lines.append("")
    return "\n".join(lines)
