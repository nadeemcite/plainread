"""FakeLLM: same interface as LLMClient, deterministic, with failure modes."""

from __future__ import annotations

import json
import re

from plainread.checks import TAG_RE
from plainread.llm import ContextTooLong, LLMError

NAME_RE = re.compile(r"\b([A-Z][a-z]{3,})\b")
SKIP_NAMES = {
    "Chapter",
    "Stave",
    "There",
    "This",
    "That",
    "What",
    "When",
    "Then",
    "They",
    "Christmas",
}


class Crash(Exception):
    pass


def _section(text: str, tag: str) -> str:
    m = re.search(rf"<{tag}>\n?(.*?)\n?</{tag}>", text, re.S)
    return m.group(1) if m else ""


def parse_source(user: str) -> list[tuple[str, str]]:
    blocks: list[tuple[str, list[str]]] = []
    for line in _section(user, "source").splitlines():
        m = TAG_RE.match(line)
        if m:
            blocks.append((m.group(1), []))
        elif blocks:
            blocks[-1][1].append(line)
    return [(bid, "\n".join(lines).strip()) for bid, lines in blocks]


class FakeLLM:
    def __init__(
        self,
        drop_tag_once: set[str] | None = None,
        drop_tag_always: set[str] | None = None,
        repeat_overlap: set[str] | None = None,
        recap: set[str] | None = None,
        crash_at: str | None = None,
        context_limit_blocks: int | None = None,
        bad_json_always: bool = False,
        lang_marker: str | None = None,
        repeat_last: set[str] | None = None,
    ):
        self.repeat_last = repeat_last or set()
        # Keys are the first block id of a chunk, e.g. "c06-b0004".
        self.drop_tag_once = drop_tag_once or set()
        self.drop_tag_always = drop_tag_always or set()
        self.repeat_overlap = repeat_overlap or set()
        self.recap = recap or set()
        self.crash_at = crash_at
        self.context_limit_blocks = context_limit_blocks
        self.bad_json_always = bad_json_always
        self.lang_marker = lang_marker
        self.calls: list[dict] = []
        self.rewrite_firsts: list[str] = []
        self.memory_calls = 0

    def chat(
        self, messages, model=None, temperature=None, max_tokens=None, json_mode=False, retries=5
    ):
        first = messages[0]["content"]
        if first.startswith("You keep reading notes"):
            return self._memory(messages)
        if first.startswith("You help clean a book"):
            self.calls.append({"kind": "judge", "messages": messages})
            return "KEEP fine", {"prompt_tokens": 10, "completion_tokens": 2}
        if first.startswith("You rewrite books"):
            return self._rewrite(messages)
        self.calls.append({"kind": "other", "messages": messages})
        return "OK", {"prompt_tokens": 3, "completion_tokens": 1}

    # ------------------------------------------------------------------
    def _rewrite(self, messages):
        user = messages[1]["content"]
        blocks = parse_source(user)
        first_id = blocks[0][0]
        repair = len(messages) > 2
        self.calls.append(
            {"kind": "rewrite", "first": first_id, "repair": repair, "messages": messages}
        )
        if not repair:
            self.rewrite_firsts.append(first_id)
        if self.crash_at and first_id == self.crash_at:
            raise Crash(f"crash at {first_id}")
        if self.context_limit_blocks and len(blocks) > self.context_limit_blocks:
            raise ContextTooLong("maximum context length exceeded")
        out = []
        for bid, text in blocks:
            text = text.replace("(VERSE)\n", "")
            new = text.upper()
            if self.lang_marker:
                new = self.lang_marker + " " + new
            out.append((bid, new))
        if (first_id in self.drop_tag_always) or (first_id in self.drop_tag_once and not repair):
            out = out[:-1]
        if first_id in self.repeat_overlap and not repair:
            tail = _section(user, "previous_text").split("\n", 1)[-1].strip()
            out[0] = (out[0][0], tail + " " + out[0][1])
        if first_id in self.repeat_last and not repair:
            from plainread.chunking import split_sentences

            tail = _section(user, "previous_text").split("\n", 1)[-1].strip()
            out[0] = (out[0][0], split_sentences(tail)[-1] + " " + out[0][1])
        if first_id in self.recap and not repair:
            out[0] = (out[0][0], "As we saw before, " + out[0][1])
        reply = "\n".join(f"[[{bid}]]\n{t}" for bid, t in out)
        n_in = sum(len(m["content"]) for m in messages) // 4
        return reply, {"prompt_tokens": n_in, "completion_tokens": len(reply) // 4}

    def _memory(self, messages):
        self.memory_calls += 1
        prompt = messages[0]["content"]
        self.calls.append({"kind": "memory", "messages": messages})
        if self.bad_json_always:
            return "not json at all", {"prompt_tokens": 10, "completion_tokens": 3}
        notes = _section(prompt, "current_notes").strip().splitlines()
        story = notes[0] if notes else ""
        part = _section(prompt, "part_original")
        words = part.split()[:6]
        if story.startswith("This is the start"):
            story = ""
        story = (story + f" Then: {' '.join(words)}.").strip()
        names = []
        for n in NAME_RE.findall(part):
            if n not in SKIP_NAMES and n not in names:
                names.append(n)
        data = {
            "story_so_far": story,
            "now": f"Reading near: {' '.join(words[:3])}",
            "new_terms": [
                {"source": n, "type": "character", "render": n, "aliases": [], "note": "seen"}
                for n in names[:12]
            ],
            "updated_notes": [],
        }
        return json.dumps(data), {"prompt_tokens": len(prompt) // 4, "completion_tokens": 50}


class FailingLLM(FakeLLM):
    """Raises LLMError on the Nth rewrite call (API down mid-run)."""

    def __init__(self, fail_on_first_id: str):
        super().__init__()
        self.fail_on = fail_on_first_id

    def _rewrite(self, messages):
        blocks = parse_source(messages[1]["content"])
        if blocks[0][0] == self.fail_on:
            raise LLMError("The API failed after 6 tries: APIConnectionError")
        return super()._rewrite(messages)
