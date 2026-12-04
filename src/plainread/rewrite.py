"""Main sequential rewrite loop: prompt -> rewrite -> checks -> repair -> memory -> save."""

from __future__ import annotations

import copy
import logging
import time
from dataclasses import dataclass, field

from . import prompts
from .checks import CheckContext, CheckResult, SourceBlock, run_checks
from .chunking import Chunk, base_id
from .config import LEVEL_RULES
from .llm import ContextTooLong, LLMError
from .memory import (
    START_STORY,
    Memory,
    extract_json,
    fallback_names,
    glossary_lines,
    merge_update,
    overlap_tail,
    relevant_terms,
    shorten_story,
    touch_terms,
    valid_update,
)
from .tokens import estimate_tokens

log = logging.getLogger("plainread.rewrite")

NOT_SIMPLIFIED = "[not simplified]"
GLOSSARY_BUDGET = 400
STORY_BUDGET = 400
OVERLAP_BUDGET = 150


@dataclass
class RunResult:
    outputs: dict[str, str] = field(default_factory=dict)
    records: list[dict] = field(default_factory=list)
    reused: int = 0
    stopped_early: bool = False

    @property
    def needs_review(self) -> list[dict]:
        return [r for r in self.records if r["checks"].get("needs_review")]


HINGLISH_RULE = (
    "- Write Hinglish: everyday Hindi as people in India type it in messages, in Roman "
    "(Latin) letters only, never Devanagari. Use Hindi grammar and Hindi words (hai, tha, "
    "ka, ki, ke, mein, aur, nahi). Use an English word only for things Hinglish speakers "
    "always say in English (phone, office, school). Translate story words such as people's "
    "jobs, events and objects into Hindi (priest: paadri, burial: dafan).\n"
)

# "Keep key terms" mode: a translation that leaves the important words in English.
KEEP_TERMS_RULE = (
    "- Keep key terms in English: leave the important words a reader would want to learn "
    "or look up (key nouns, ideas, titles, jobs, objects that matter in the scene) in "
    "English, in Latin letters, every time they appear. Write every other word, and all "
    "of the grammar, in {language_name}. Never leave a whole sentence in English. Keep "
    "about one word in eight or fewer in English.\n"
)


def system_prompt(settings, has_verse: bool) -> str:
    tr = ""
    if settings.translating:
        tr = (
            f"- Write in natural, simple {settings.language_name} that a reader at this level can "
            "understand. Keep names in the spelling given in the glossary. Do not leave English "
            "sentences untranslated, except names and terms the glossary keeps in English.\n"
        )
        if settings.lang == "hi-latn":
            tr += HINGLISH_RULE
        if settings.keep_terms:
            tr += KEEP_TERMS_RULE.format(language_name=settings.language_name)
    verse = ""
    if has_verse and settings.verse == "both":
        verse = (
            "- For blocks marked (VERSE), return the original lines unchanged, then a line "
            "starting with 'In simple words:' and a short plain meaning.\n"
        )
    return prompts.fill(
        "rewrite_system",
        language_name=settings.language_name,
        level=settings.level,
        level_rules=LEVEL_RULES[settings.level],
        translation_rules=tr,
        verse_rules=verse,
    )


def tagged_blocks(blocks, verse_mode: str) -> str:
    parts = []
    for b in blocks:
        mark = "(VERSE)\n" if b.kind == "verse" and verse_mode == "both" else ""
        parts.append(f"[[{b.id}]]\n{mark}{b.text}")
    return "\n".join(parts)


class Rewriter:
    def __init__(self, book, chunks: list[Chunk], settings, llm, ckpt, cache_keys, on_chunk=None):
        self.book = book
        self.chunks = chunks
        self.settings = settings
        self.llm = llm
        self.ckpt = ckpt
        self.cache_keys = cache_keys
        self.on_chunk = on_chunk
        self.chapter_count = len(book.chapters)

    # ---------------------------------------------------------- prompts --
    def user_prompt(
        self, chunk: Chunk, blocks, memory: Memory, tail: str, gl_budget: int, story_budget: int
    ) -> str:
        text = "\n".join(b.text for b in blocks)
        terms = relevant_terms(memory, text)
        story = memory.story_so_far or START_STORY
        if memory.now and story != START_STORY:
            story = f"{story}\nNow: {memory.now}"
        return prompts.fill(
            "rewrite_user",
            title=self.book.title,
            authors=", ".join(self.book.authors),
            chapter_index=chunk.chapter_index,
            chapter_count=self.chapter_count,
            chapter_title=chunk.chapter_title,
            chunk_in_chapter=chunk.chunk_in_chapter,
            glossary_lines=glossary_lines(terms, gl_budget) if gl_budget > 0 else "(empty)",
            story_so_far=shorten_story(story, story_budget),
            overlap_tail=tail,
            tagged_blocks=tagged_blocks(blocks, self.settings.verse),
        )

    def build_messages(self, chunk, blocks, memory, tail) -> tuple[list[dict], int]:
        has_verse = any(b.kind == "verse" for b in blocks)
        system = system_prompt(self.settings, has_verse)
        src_tokens = sum(estimate_tokens(b.text) for b in blocks)
        factor = 2.5 if self.settings.translating else 1.8
        if has_verse and self.settings.verse == "both":
            factor += 0.7
        max_out = self.settings.output_budget(int(src_tokens * factor) + 200)
        gl, st = GLOSSARY_BUDGET, STORY_BUDGET
        while True:
            user = self.user_prompt(chunk, blocks, memory, tail, gl, st)
            total = estimate_tokens(system) + estimate_tokens(user) + max_out
            if total <= self.settings.context_tokens:
                break
            if gl > 0:
                gl = max(0, gl - 100)  # cut glossary first
            elif st > 50:
                st = max(50, st - 100)  # then shorten the story so far
            else:
                raise ContextTooLong("prompt does not fit the context window")
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        return messages, max_out

    def check_context(self, blocks, memory: Memory, tail: str, recent: list[str]) -> CheckContext:
        names = [
            (t.source, [t.render, *t.aliases])
            for t in memory.terms
            if t.type in ("character", "place")
        ]
        known = "\n".join(
            [memory.story_so_far, memory.now]
            + [" ".join([t.source, t.render, *t.aliases, t.note]) for t in memory.terms]
        )
        s = self.settings
        return CheckContext(
            blocks=[SourceBlock(b.id, b.text, b.kind) for b in blocks],
            overlap_tail=tail,
            recent_outputs=recent,
            names=names,
            known_text=known,
            translating=s.translating,
            lang=s.lang,
            ratio_chunk=s.ratio_tr if s.translating else s.ratio_en,
            ratio_block=s.ratio_block,
            verse_both=s.verse == "both",
        )

    # ---------------------------------------------------------- one call --
    def rewrite_blocks(
        self, chunk, blocks, memory, tail, recent, usage_acc
    ) -> tuple[dict[str, str], CheckResult, int]:
        """Rewrite + checks + at most one repair. Splits in half on context errors."""
        try:
            messages, max_out = self.build_messages(chunk, blocks, memory, tail)
            reply, usage = self.llm.chat(messages, model=self.settings.model, max_tokens=max_out)
        except ContextTooLong:
            if len(blocks) < 2:
                raise LLMError(
                    f"Block {blocks[0].id} is too long for the model's context window."
                ) from None
            half = len(blocks) // 2
            log.info(
                "chunk %d: context too long, splitting %d blocks in half", chunk.index, len(blocks)
            )
            out_a, res_a, att_a = self.rewrite_blocks(
                chunk, blocks[:half], memory, tail, recent, usage_acc
            )
            tail_b = overlap_tail("\n".join(out_a[b.id] for b in blocks[:half] if b.id in out_a))
            out_b, res_b, att_b = self.rewrite_blocks(
                chunk, blocks[half:], memory, tail_b, recent + [" ".join(out_a.values())], usage_acc
            )
            merged = CheckResult({**out_a, **out_b})
            for r in (res_a, res_b):
                merged.problems += r.problems
                merged.warnings += r.warnings
                merged.review += r.review
                merged.stripped += r.stripped
            merged.warnings.append("chunk was split in half: context too long")
            return merged.output, merged, max(att_a, att_b)
        _add_usage(usage_acc, usage)
        ctx = self.check_context(blocks, memory, tail, recent)
        result = run_checks(reply, ctx)
        attempts = 1
        if not result.passed:
            problem = "; ".join(result.problems[:4])
            log.info("chunk %d: repair (%s)", chunk.index, problem)
            repair = prompts.fill(
                "repair",
                problem=problem,
                expected_ids=" ".join(f"[[{b.id}]]" for b in blocks),
            )
            messages2 = messages + [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": repair},
            ]
            try:
                reply2, usage2 = self.llm.chat(
                    messages2, model=self.settings.model, max_tokens=max_out
                )
                _add_usage(usage_acc, usage2)
                attempts = 2
                result2 = run_checks(reply2, ctx)
                if result2.score() <= result.score():
                    result = result2
            except ContextTooLong:
                result.warnings.append("repair did not fit the context window")
        output = dict(result.output)
        for b in blocks:
            if not output.get(b.id, "").strip():
                output[b.id] = f"{NOT_SIMPLIFIED} {b.text}"
        return output, result, attempts

    # ---------------------------------------------------------- memory ---
    def update_memory(
        self, chunk, memory: Memory, output: dict[str, str], usage_acc
    ) -> tuple[Memory, list[str]]:
        warnings: list[str] = []
        s = self.settings
        render_rule = ""
        if s.translating:
            render_rule = (
                f", written in {s.language_name} script if that is normal for names in "
                f"{s.language_name}. Choose one spelling and keep it"
            )
        src = chunk.source_text
        rewritten = "\n\n".join(output.get(b.id, "") for b in chunk.blocks)
        terms = relevant_terms(memory, src)
        msg = prompts.fill(
            "memory_update",
            render_rule=render_rule,
            story_so_far=memory.story_so_far or START_STORY,
            now=memory.now or "",
            glossary_lines=glossary_lines(terms, GLOSSARY_BUDGET),
            source_text=src,
            rewritten_text=rewritten,
        )
        messages = [{"role": "user", "content": msg}]
        model = s.effective_judge_model
        for attempt in range(2):
            try:
                reply, usage = self.llm.chat(
                    messages,
                    model=model,
                    temperature=0.2,
                    max_tokens=s.memory_max_tokens,
                    json_mode=True,
                )
            except ContextTooLong:
                warnings.append("memory update did not fit the context window")
                break
            _add_usage(usage_acc, usage)
            data = extract_json(reply)
            if valid_update(data):
                new = merge_update(memory, data, chunk.index, s.translating)
                touch_terms(new, src, chunk.index)
                return new, warnings
            messages = messages + [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": "Return only valid JSON."},
            ]
            del attempt
        warnings.append("memory update failed twice; kept previous memory and added names by scan")
        new = fallback_names(memory, src, chunk.index)
        touch_terms(new, src, chunk.index)
        return new, warnings

    # ---------------------------------------------------------- loop -----
    def run(
        self, resume: bool = False, sample: int | None = None, memory: Memory | None = None
    ) -> RunResult:
        """memory: starting memory (the evals pass earlier-chapter context); default empty."""
        result = RunResult()
        memory = memory or Memory()
        prev_output = None
        recent: list[str] = []
        start = 0
        if resume:
            chain = self.ckpt.load_chain(self.chunks, self.cache_keys)
            for rec in chain:
                result.records.append(rec)
                result.outputs.update(rec["output"])
                text = _chunk_text(rec["output"], rec["block_ids"])
                recent = (recent + [text])[-3:]
                prev_output = text
            if chain:
                memory = Memory.from_dict(chain[-1]["memory_after"])
            start = len(chain)
            result.reused = start
        end = len(self.chunks) if not sample else min(sample, len(self.chunks))
        for i in range(start, end):
            chunk = self.chunks[i]
            t0 = time.monotonic()
            usage = {"prompt_tokens": 0, "completion_tokens": 0}
            tail = overlap_tail(prev_output, 3, OVERLAP_BUDGET)
            output, res, attempts = self.rewrite_blocks(
                chunk, chunk.blocks, memory, tail, recent, usage
            )
            new_memory, mem_warnings = self.update_memory(chunk, memory, output, usage)
            needs_review = bool(res.problems or res.review)
            record = {
                "chunk_index": chunk.index,
                "cache_key": self.cache_keys[i],
                "block_ids": chunk.block_ids,
                "output": output,
                "memory_after": new_memory.to_dict(),
                "checks": {
                    "passed": res.passed,
                    "problems": res.problems,
                    "warnings": res.warnings + mem_warnings,
                    "review": res.review,
                    "stripped": res.stripped,
                    "needs_review": needs_review,
                },
                "usage": {**usage, "seconds": round(time.monotonic() - t0, 2)},
                "attempts": attempts,
                "chapter_title": chunk.chapter_title,
            }
            # Done only after checks and memory both succeeded: saved in one file.
            if self.ckpt is not None:
                self.ckpt.write_chunk(record)
            result.records.append(record)
            result.outputs.update(output)
            text = _chunk_text(output, chunk.block_ids)
            recent = (recent + [text])[-3:]
            prev_output = text
            memory = new_memory
            if self.on_chunk:
                self.on_chunk(chunk, record)
        result.stopped_early = end < len(self.chunks)
        return result


def _chunk_text(output: dict[str, str], ids: list[str]) -> str:
    return "\n".join(output.get(i, "") for i in ids)


def _add_usage(acc: dict, usage: dict) -> None:
    acc["prompt_tokens"] = acc.get("prompt_tokens", 0) + (usage.get("prompt_tokens") or 0)
    acc["completion_tokens"] = acc.get("completion_tokens", 0) + (
        usage.get("completion_tokens") or 0
    )


# ------------------------------------------------------------ assemble ---


def merge_parts(outputs: dict[str, str]) -> dict[str, str]:
    """Join oversize-paragraph parts (c01-b0001~1, ~2) back into one block text."""
    merged: dict[str, list[tuple[int, str]]] = {}
    for bid, text in outputs.items():
        part = int(bid.split("~")[1]) if "~" in bid else 0
        merged.setdefault(base_id(bid), []).append((part, text))
    return {k: " ".join(t for _, t in sorted(v)) for k, v in merged.items()}


def _same_title(a: str, b: str) -> bool:
    import re

    na = re.sub(r"\W+", "", a.lower())
    nb = re.sub(r"\W+", "", b.lower())
    return bool(na) and (na == nb or na in nb or nb in na)


def apply_outputs(book, outputs: dict[str, str], only_done: bool = False):
    """New Book with rewritten text in place.

    only_done (for --sample): the book stops after the last rewritten block.
    """
    book = copy.deepcopy(book)
    final = merge_parts(outputs)
    positions = [
        (ci, bi)
        for ci, ch in enumerate(book.chapters)
        for bi, b in enumerate(ch.blocks)
        if b.id in final
    ]
    stop = max(positions) if (only_done and positions) else None
    chapters = []
    for ci, ch in enumerate(book.chapters):
        if stop is not None and ci > stop[0]:
            break
        blocks = ch.blocks if stop is None or ci < stop[0] else ch.blocks[: stop[1] + 1]
        original = {b.id: b.text for b in blocks}
        for b in blocks:
            if b.id in final:
                b.text = final[b.id]
                b.html = None  # inline markup cannot be mapped onto new words
        ch.blocks = blocks
        ch.original_title = ch.title
        head = next(
            (
                b
                for b in blocks
                if b.kind == "heading" and b.id in final and _same_title(original[b.id], ch.title)
            ),
            None,
        )
        if head is not None:
            new_title = head.text.replace(NOT_SIMPLIFIED, "").strip()
            ch.title = new_title or ch.title
        chapters.append(ch)
    book.chapters = chapters
    return book
