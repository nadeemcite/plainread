"""Book model shared by every stage. JSON (de)serialisation for checkpoints."""

from __future__ import annotations

import base64
import json
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

BLOCK_KINDS = {
    "heading",
    "paragraph",
    "quote",
    "epigraph",
    "verse",
    "list_item",
    "caption",
    "image",
    "toc",
    "title_page",
    "copyright",
    "separator",
    "footnote",
    "cover",
}

# Kinds that are never sent to the model.
NO_REWRITE_KINDS = {"image", "toc", "copyright", "cover", "separator", "title_page"}


@dataclass
class Block:
    id: str
    kind: str
    text: str
    html: str | None = None
    level: int | None = None
    image_ref: str | None = None
    source_loc: str = ""
    protected: bool = False
    rewrite: bool = True

    def copy(self, **kw) -> Block:
        return replace(self, **kw)


@dataclass
class Chapter:
    id: str
    title: str
    blocks: list[Block] = field(default_factory=list)
    is_front_matter: bool = False
    is_back_matter: bool = False
    # Set after rewriting: the source title, shown under the rewritten one.
    original_title: str | None = None


@dataclass
class Book:
    title: str
    authors: list[str]
    language: str
    cover_image: str | None
    assets: dict[str, bytes]
    chapters: list[Chapter]
    source_format: str
    source_sha256: str
    # Reader notes for the cleanup report (e.g. tiny images skipped).
    reader_log: list[dict] = field(default_factory=list)

    def all_blocks(self):
        for ch in self.chapters:
            yield from ch.blocks

    def block_count(self) -> int:
        return sum(len(c.blocks) for c in self.chapters)

    def word_count(self) -> int:
        return sum(len(b.text.split()) for b in self.all_blocks())

    # ---- JSON ----
    def to_dict(self) -> dict:
        d = asdict(self)
        d["assets"] = {k: base64.b64encode(v).decode() for k, v in self.assets.items()}
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Book:
        chapters = [
            Chapter(
                id=c["id"],
                title=c["title"],
                blocks=[Block(**b) for b in c["blocks"]],
                is_front_matter=c.get("is_front_matter", False),
                is_back_matter=c.get("is_back_matter", False),
                original_title=c.get("original_title"),
            )
            for c in d["chapters"]
        ]
        return cls(
            title=d["title"],
            authors=list(d["authors"]),
            language=d["language"],
            cover_image=d.get("cover_image"),
            assets={k: base64.b64decode(v) for k, v in d.get("assets", {}).items()},
            chapters=chapters,
            source_format=d["source_format"],
            source_sha256=d["source_sha256"],
            reader_log=list(d.get("reader_log", [])),
        )

    def save(self, path: Path) -> None:
        from .checkpoint import atomic_write_text

        atomic_write_text(path, json.dumps(self.to_dict(), ensure_ascii=False))

    @classmethod
    def load(cls, path: Path) -> Book:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def slugify(text: str) -> str:
    import re
    import unicodedata

    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-zA-Z0-9]+", "-", t).strip("-").lower()
    return t or "book"
