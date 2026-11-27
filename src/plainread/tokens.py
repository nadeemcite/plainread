"""Token estimate. Kept behind one function so a real tokenizer can be added later."""

from __future__ import annotations

import math

CHARS_PER_TOKEN = 3.5
MARGIN = 1.10


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return math.ceil(len(text) / CHARS_PER_TOKEN * MARGIN)
