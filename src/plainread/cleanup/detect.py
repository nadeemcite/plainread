"""Score blocks and spans as junk. Each candidate gets a 0-1 score and reasons."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from . import patterns as P

ZONE_RE = re.compile(r"\((header|footer)\)$")
PAGE_RE = re.compile(r"^page (\d+)")


@dataclass
class Candidate:
    block_id: str
    location: str
    text: str
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    span: tuple[int, int] | None = None  # for inline removals
    best_reason: str = ""  # the reason that gave the top score

    def add(self, rule: str, score: float, reason: str | None = None) -> None:
        reason = reason or rule
        self.rules.append(rule)
        self.reasons.append(reason)
        if score >= self.score:
            self.score = score
            self.best_reason = reason


def _page_of(loc: str) -> int | None:
    m = PAGE_RE.match(loc)
    return int(m.group(1)) if m else None


def _zone_of(loc: str) -> str | None:
    m = ZONE_RE.search(loc)
    return m.group(1) if m else None


def _file_of(loc: str) -> str:
    return loc.split("#")[0]


def detect(book, blocklist: list[P.Pattern], header_frac: float = 0.30, low_frac: float = 0.10):
    """Return (block candidates by id, inline span candidates)."""
    blocks = list(book.all_blocks())
    cands: dict[str, Candidate] = {}
    spans: list[Candidate] = []

    def cand(b) -> Candidate:
        if b.id not in cands:
            cands[b.id] = Candidate(b.id, b.source_loc, b.text)
        return cands[b.id]

    def scored(b, rule, score, reason=None):
        cand(b).add(rule, score, reason)

    pages = [p for p in (_page_of(b.source_loc) for b in blocks) if p]
    n_pages = max(pages) if pages else 0

    # 1. Repeated lines in header/footer zones (PDF), and repeated short body lines.
    if book.source_format == "pdf" and n_pages:
        zone_pages: dict[str, set[int]] = defaultdict(set)
        body_pages: dict[str, set[int]] = defaultdict(set)
        for b in blocks:
            if not b.text or len(b.text) > 120:
                continue
            key = P.normalise_line(b.text)
            pg = _page_of(b.source_loc)
            if pg is None:
                continue
            if _zone_of(b.source_loc):
                zone_pages[key].add(pg)
            elif len(b.text) < 80:
                body_pages[key].add(pg)
        for b in blocks:
            if not b.text or len(b.text) > 120:
                continue
            key = P.normalise_line(b.text)
            zone = _zone_of(b.source_loc)
            counts = zone_pages if zone else body_pages
            pages_hit = counts.get(key, set()) | (zone_pages.get(key, set()) if not zone else set())
            frac = len(pages_hit) / n_pages
            if len(pages_hit) < 2:
                continue
            label = f"repeated_line ({frac:.0%} of pages)"
            if frac > header_frac:
                scored(b, "repeated_line", 0.9 if zone else 0.85, label)
            elif frac >= low_frac:
                scored(b, "repeated_line", 0.6, label)

        # 3. Page numbers lined up with the real page index.
        offsets = Counter()
        nums = {}
        for b in blocks:
            if not _zone_of(b.source_loc):
                continue
            n = P.page_number_of(b.text)
            pg = _page_of(b.source_loc)
            if n is not None and pg is not None:
                nums[b.id] = (n, pg)
                offsets[pg - n] += 1
        common = offsets.most_common(1)[0][0] if offsets else None
        for b in blocks:
            if b.id in nums:
                n, pg = nums[b.id]
                if common is not None and abs((pg - n) - common) <= 0:
                    scored(b, "page_number", 0.95, "page_number")
                else:
                    scored(b, "page_number", 0.7, "page_number (offset does not match)")
            elif _zone_of(b.source_loc) and P.is_roman_page(b.text):
                scored(b, "page_number", 0.9, "page_number (roman)")

    # 2. Repeated short blocks across EPUB spine files.
    if book.source_format == "epub":
        files: dict[str, set[str]] = defaultdict(set)
        for b in blocks:
            if b.text and len(b.text) < 200:
                files[P.normalise_line(b.text)].add(_file_of(b.source_loc))
        for b in blocks:
            if not b.text or len(b.text) >= 200:
                continue
            nf = len(files[P.normalise_line(b.text)])
            if nf >= 3:
                strong = bool(P.URL_RE.search(b.text)) or any(
                    p.regex.search(b.text) for p in blocklist
                )
                scored(b, "repeated_block", 0.95 if strong else 0.7, f"repeated_block ({nf} files)")

    for b in blocks:
        t = b.text
        if not t or b.kind in ("image", "cover"):
            continue
        # 4. URLs and domains.
        if P.URL_RE.search(t):
            share = P.url_share(t)
            words = len(t.split())
            if share >= 0.5 or (words <= 6 and share >= 0.25):
                scored(b, "url_line", 0.8, "url_line")
            else:
                scored(b, "url_in_sentence", 0.2, "url_in_sentence")
        # 6. Promo phrases next to a domain.
        if P.PROMO_RE.search(t) and P.URL_RE.search(t) and len(t) < 300:
            scored(b, "promo_phrase", 0.85, "promo_phrase")
        # 7. Garbage ratio.
        stripped = t.strip()
        if len(stripped) > 3 and P.letter_ratio(stripped) < 0.4 and b.kind != "separator":
            scored(b, "garbage", 0.7, "garbage (few letters)")
        # 5. Blocklist: whole block or inline span.
        for pat in blocklist:
            for m in pat.regex.finditer(t):
                rest = (t[: m.start()] + t[m.end() :]).strip()
                rest_words = len(re.findall(r"[A-Za-z]{2,}", rest))
                if rest_words <= 3 or len(m.group(0)) >= 0.6 * len(t.strip()):
                    scored(b, "blocklist", 0.95, f"blocklist: {pat.source}")
                else:
                    loc = b.source_loc
                    pg = _page_of(loc)
                    loc = f"page {pg} (inline)" if pg else f"{loc} (inline)"
                    sc = Candidate(b.id, loc, m.group(0), span=(m.start(), m.end()))
                    sc.add("blocklist", 0.95, f"blocklist: {pat.source}")
                    spans.append(sc)
    # Promo spine files: a short file where every text block is junk.
    if book.source_format == "epub":
        by_file: dict[str, list] = defaultdict(list)
        for b in blocks:
            by_file[_file_of(b.source_loc)].append(b)
        for f, bs in by_file.items():
            text_bs = [b for b in bs if b.text]
            total = sum(len(b.text) for b in text_bs)
            if not text_bs or total > 600:
                continue
            if all(cands.get(b.id) and cands[b.id].score >= 0.8 for b in text_bs):
                for b in text_bs:
                    scored(b, "promo_file", 0.95, f"promo_file ({f.rsplit('/', 1)[-1]})")
    return cands, _dedupe_spans(spans)


def _dedupe_spans(spans: list[Candidate]) -> list[Candidate]:
    """Overlapping matches in one block: keep the longest."""
    out: list[Candidate] = []
    for s in sorted(spans, key=lambda s: (s.block_id, s.span[0], -(s.span[1] - s.span[0]))):
        if out and out[-1].block_id == s.block_id and s.span[0] < out[-1].span[1]:
            if s.span[1] > out[-1].span[1]:
                prev = out[-1]
                prev.span = (prev.span[0], s.span[1])
            continue
        out.append(s)
    return out
