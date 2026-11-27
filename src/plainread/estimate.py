"""Token, time and cost estimate printed before a run."""

from __future__ import annotations

import re
from dataclasses import dataclass

SYSTEM_TOKENS = 600
GLOSSARY_TOKENS = 400
MEMORY_TOKENS = 400
OVERLAP_TOKENS = 150
MEMORY_PROMPT_TOKENS = 600
MEMORY_OUTPUT_TOKENS = 450
OUTPUT_RATIO = 1.3
REPAIR_RATE = 0.10


@dataclass
class Estimate:
    title: str
    source_format: str
    pages: int | None
    words: int
    chapters: int
    chunks: int
    max_chunk_tokens: int
    rewrite_calls: int
    memory_calls: int
    repairs: int
    input_tokens: int
    output_tokens: int
    seconds: float
    cost: float
    priced: bool
    tokens_per_sec: float

    def lines(self) -> list[str]:
        src = f"{self.pages} pages, PDF" if self.pages else self.source_format.upper()
        cost = f"${self.cost:,.2f}"
        if not self.priced:
            cost += " (set PLAINREAD_PRICE_IN / PLAINREAD_PRICE_OUT for paid APIs)"
        return [
            f"Book:            {self.title} ({src})",
            f"After cleanup:   {self.words:,} words, {self.chapters} chapters",
            f"Chunks:          {self.chunks} (max {self.max_chunk_tokens:,} tokens each)",
            f"Model calls:     ~{self.rewrite_calls + self.memory_calls} rewrite + memory, "
            f"+~{self.repairs} repairs expected",
            f"Tokens (est.):   ~{_k(self.input_tokens)} input, ~{_k(self.output_tokens)} output",
            f"Time (est.):     ~{_dur(self.seconds)} at {self.tokens_per_sec:g} output tokens/sec",
            f"Cost (est.):     {cost}",
        ]

    def text(self) -> str:
        return "\n".join(self.lines())


def _k(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1000:
        return f"{round(n / 1000)}k"
    return str(n)


def _dur(sec: float) -> str:
    m = int(round(sec / 60))
    if m < 1:
        return f"{int(sec)}s"
    h, m = divmod(m, 60)
    return f"{h}h {m}m" if h else f"{m}m"


def book_pages(book) -> int | None:
    if book.source_format != "pdf":
        return None
    nums = [
        int(m.group(1)) for b in book.all_blocks() if (m := re.match(r"page (\d+)", b.source_loc))
    ]
    return max(nums) if nums else None


def make_estimate(book, chunks, settings, raw_book=None) -> Estimate:
    chunk_tokens = [c.tokens for c in chunks]
    rewrite_in = sum(
        SYSTEM_TOKENS + GLOSSARY_TOKENS + MEMORY_TOKENS + OVERLAP_TOKENS + t for t in chunk_tokens
    )
    rewrite_out = sum(int(OUTPUT_RATIO * t) for t in chunk_tokens)
    memory_in = sum(t + int(OUTPUT_RATIO * t) + MEMORY_PROMPT_TOKENS for t in chunk_tokens)
    memory_out = MEMORY_OUTPUT_TOKENS * len(chunks)
    repairs = round(REPAIR_RATE * len(chunks))
    avg_chunk = (sum(chunk_tokens) / len(chunks)) if chunks else 0
    repair_in = int(
        repairs
        * (SYSTEM_TOKENS + GLOSSARY_TOKENS + MEMORY_TOKENS + OVERLAP_TOKENS + 2.3 * avg_chunk)
    )
    repair_out = int(repairs * OUTPUT_RATIO * avg_chunk)
    total_in = rewrite_in + memory_in + repair_in
    total_out = rewrite_out + memory_out + repair_out
    seconds = total_out / settings.tokens_per_sec if settings.tokens_per_sec else 0
    cost = total_in / 1e6 * settings.price_in + total_out / 1e6 * settings.price_out
    return Estimate(
        title=book.title,
        source_format=book.source_format,
        pages=book_pages(raw_book or book),
        words=book.word_count(),
        chapters=len(book.chapters),
        chunks=len(chunks),
        max_chunk_tokens=settings.max_chunk_tokens,
        rewrite_calls=len(chunks),
        memory_calls=len(chunks),
        repairs=repairs,
        input_tokens=total_in,
        output_tokens=total_out,
        seconds=seconds,
        cost=cost,
        priced=bool(settings.price_in or settings.price_out),
        tokens_per_sec=settings.tokens_per_sec,
    )
