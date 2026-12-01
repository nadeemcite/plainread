"""Per-chunk cache, state.json, invalidation. Atomic writes. Never stores secrets."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def atomic_write_json(path: Path, data) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=1))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chunk_cache_keys(chunks, settings, prompt_versions: dict[str, int]) -> list[str]:
    """sha256(model|level|lang|prompt_versions|source_text_hash|prev_chunk_cache_key).

    Each key includes the one before it, so a change early in the book invalidates
    everything after it (memory flows forward).
    """
    pv = json.dumps(prompt_versions, sort_keys=True)
    keys: list[str] = []
    prev = ""
    for c in chunks:
        src_hash = sha256_text("\n␞".join(f"{b.id}␟{b.kind}␟{b.text}" for b in c.blocks))
        raw = "|".join(
            [
                settings.model,
                settings.effective_judge_model,
                settings.level,
                (settings.lang or "")
                + ("+keep-terms" if getattr(settings, "keep_terms", False) else ""),
                settings.verse,
                pv,
                src_hash,
                prev,
            ]
        )
        prev = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        keys.append(prev)
    return keys


class Checkpoint:
    def __init__(self, root: Path, source_sha256: str, settings_hash: str):
        self.root = Path(root)
        self.source_sha256 = source_sha256
        self.settings_hash = settings_hash
        self.dir = self.root / f"{source_sha256[:16]}-{settings_hash[:8]}"

    @property
    def state_path(self) -> Path:
        return self.dir / "state.json"

    @property
    def chunks_dir(self) -> Path:
        return self.dir / "chunks"

    def exists(self) -> bool:
        return self.state_path.exists() or self.chunks_dir.exists()

    def siblings(self) -> list[Path]:
        """Other saved runs for the same source file with different settings."""
        if not self.root.exists():
            return []
        prefix = self.source_sha256[:16] + "-"
        return [
            p
            for p in self.root.iterdir()
            if p.is_dir() and p.name.startswith(prefix) and p != self.dir
        ]

    def reset(self) -> None:
        # Only ever deletes our own checkpoint folder.
        if self.dir.exists() and self.dir.parent == self.root:
            shutil.rmtree(self.dir)

    def ensure(self) -> None:
        self.chunks_dir.mkdir(parents=True, exist_ok=True)

    def read_state(self) -> dict | None:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def write_state(self, state: dict) -> None:
        state = dict(state)
        state["source_sha256"] = self.source_sha256
        state["settings_hash"] = self.settings_hash
        atomic_write_json(self.state_path, state)

    def save_book(self, name: str, book) -> None:
        book.save(self.dir / name)

    def save_plan(self, chunks) -> None:
        atomic_write_json(self.dir / "chunks.json", [c.to_dict() for c in chunks])

    def chunk_path(self, index: int) -> Path:
        return self.chunks_dir / f"{index:04d}.json"

    def write_chunk(self, record: dict) -> None:
        atomic_write_json(self.chunk_path(record["chunk_index"]), record)

    def read_chunk(self, index: int) -> dict | None:
        try:
            data = json.loads(self.chunk_path(index).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def load_chain(self, chunks, cache_keys: list[str]) -> list[dict]:
        """Records for the longest unbroken run of valid chunk files from the start."""
        out: list[dict] = []
        for c, key in zip(chunks, cache_keys):
            rec = self.read_chunk(c.index)
            if not rec or rec.get("cache_key") != key or rec.get("block_ids") != c.block_ids:
                break
            if not isinstance(rec.get("output"), dict) or "memory_after" not in rec:
                break
            out.append(rec)
        return out
