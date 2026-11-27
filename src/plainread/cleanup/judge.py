"""Optional LLM judge for ambiguous cleanup candidates. Anything but a clear REMOVE keeps."""

from __future__ import annotations

from .. import prompts


def parse_verdict(reply: str) -> tuple[str, str]:
    text = (reply or "").strip()
    first, _, rest = text.partition(" ")
    word = first.strip(".:,!*").upper()
    if word == "REMOVE":
        return "REMOVE", rest.strip(" -:") or "judge said remove"
    return "KEEP", (rest.strip(" -:") if word == "KEEP" else f"unclear answer: {text[:60]!r}")


def judge(
    llm, model: str, before: str, candidate: str, after: str, reasons: list[str]
) -> tuple[str, str]:
    if llm is None:
        return "KEEP", "no judge"
    msg = prompts.fill(
        "judge",
        before=before or "(start)",
        candidate=candidate,
        after=after or "(end)",
        reasons=", ".join(reasons),
    )
    try:
        reply, _usage = llm.chat(
            [{"role": "user", "content": msg}], model=model, temperature=0.0, max_tokens=60
        )
    except Exception as e:  # judge failures never remove text
        return "KEEP", f"judge error: {type(e).__name__}"
    return parse_verdict(reply)
