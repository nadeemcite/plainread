"""Prompt templates stored as text files. First line: '# version: N'."""

from __future__ import annotations

import re
from functools import cache
from importlib import resources

NAMES = ("rewrite_system", "rewrite_user", "memory_update", "judge", "repair")


@cache
def load(name: str) -> tuple[int, str]:
    raw = resources.files("plainread.prompts").joinpath(f"{name}.txt").read_text(encoding="utf-8")
    first, _, rest = raw.partition("\n")
    m = re.match(r"#\s*version:\s*(\d+)", first)
    if not m:
        raise ValueError(f"prompt {name}.txt must start with '# version: N'")
    return int(m.group(1)), rest.lstrip("\n")


def text(name: str) -> str:
    return load(name)[1]


def versions() -> dict[str, int]:
    return {n: load(n)[0] for n in NAMES}


def fill(name: str, **values) -> str:
    """str.format-style fill. Literal braces in the file are written {{ }}."""
    return text(name).format(**values)
