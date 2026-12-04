"""OpenAI-compatible client wrapper: retries, rate limit, usage, clear errors."""

from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
import urllib.request

log = logging.getLogger("plainread.llm")

THINK_RE = re.compile(r"<(think|thinking|thought)>.*?</\1>", re.S | re.I)
# Gemma 4 style thought channel, if a server passes it through in the reply text.
CHANNEL_RE = re.compile(r"<\|channel>thought\b.*?(?:<channel\|>|\Z)", re.S)
CONTEXT_WORDS = re.compile(
    r"context length|maximum context|context window|too many tokens|prompt is too long|"
    r"maximum number of tokens|exceeds the (model'?s )?(context|max)",
    re.I,
)
RETRY_DELAYS = (2, 4, 8, 16, 32)


class LLMError(Exception):
    """API failed after all retries (exit 3)."""


class LLMRejected(Exception):
    """API rejected the request: bad key, missing model, bad request (no retry)."""

    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


class ContextTooLong(Exception):
    """The prompt did not fit in the model's context window."""


def strip_think(text: str) -> str:
    text = CHANNEL_RE.sub("", THINK_RE.sub("", text or ""))
    # An unclosed <think> at the start: drop up to the closing tag if any.
    if text.lstrip().lower().startswith("<think>"):
        end = text.lower().find("</think>")
        text = text[end + 8 :] if end >= 0 else ""
    return text.strip()


class RateLimiter:
    """Simple token bucket: at most `rpm` requests per minute."""

    def __init__(self, rpm: int, clock=time.monotonic, sleep=time.sleep):
        self.rpm = rpm
        self.clock = clock
        self.sleep = sleep
        self.tokens = float(rpm)
        self.last = clock()
        self.lock = threading.Lock()

    def acquire(self) -> None:
        if self.rpm <= 0:
            return
        with self.lock:
            while True:
                now = self.clock()
                self.tokens = min(self.rpm, self.tokens + (now - self.last) * self.rpm / 60.0)
                self.last = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                self.sleep((1 - self.tokens) * 60.0 / self.rpm)


class LLMClient:
    def __init__(self, settings, client=None, sleep=time.sleep, post=None):
        self.settings = settings
        self.sleep = sleep
        if client is None:
            from openai import OpenAI

            client = OpenAI(
                base_url=settings.base_url,
                api_key=settings.api_key,
                timeout=settings.timeout,
                max_retries=0,
            )
        self.client = client
        self.limiter = RateLimiter(settings.rpm, sleep=sleep)
        self.supports_json = True
        self.supports_reasoning = True
        self.post = post or _post_json
        self.done_calls = 0
        self.count_lock = threading.Lock()

    def check(self) -> None:
        """Tiny request to check URL, key and model. Raises LLMRejected / LLMError."""
        text, _ = self.chat(
            [{"role": "user", "content": "Reply with OK"}],
            model=self.settings.model,
            temperature=0.0,
            max_tokens=10,
            retries=1,
        )
        log.debug("startup check reply: %r", text[:20])

    def chat(
        self,
        messages: list[dict],
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
        retries: int = len(RETRY_DELAYS),
    ) -> tuple[str, dict]:
        import openai

        model = model or self.settings.model
        temperature = self.settings.temperature if temperature is None else temperature
        # stream=False on purpose: some OpenAI-compatible routers stream by default
        # when the field is missing, and this client reads one JSON reply.
        kwargs: dict = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens:
            kwargs["max_tokens"] = max(int(max_tokens), self.settings.min_output_tokens)
        if self.settings.reasoning_effort and self.supports_reasoning:
            kwargs["reasoning_effort"] = self.settings.reasoning_effort
        if json_mode and self.supports_json:
            kwargs["response_format"] = {"type": "json_object"}

        attempt = 0
        while True:
            self.limiter.acquire()
            t0 = time.monotonic()
            try:
                resp = self.client.chat.completions.create(**kwargs)
            except openai.BadRequestError as e:
                msg = _err_text(e)
                if CONTEXT_WORDS.search(msg):
                    raise ContextTooLong(msg) from e
                if "reasoning_effort" in kwargs and re.search(r"reasoning|think", msg, re.I):
                    log.warning("server rejected reasoning_effort; continuing without it")
                    self.supports_reasoning = False
                    kwargs.pop("reasoning_effort")
                    continue
                if "response_format" in kwargs and re.search(r"response_format|json", msg, re.I):
                    log.debug("server does not support response_format; retrying without it")
                    self.supports_json = False
                    kwargs.pop("response_format")
                    continue
                raise LLMRejected(f"The API rejected the request (400): {msg[:200]}", 400) from e
            except openai.AuthenticationError as e:
                raise LLMRejected(
                    "The API rejected the request (401). Check PLAINREAD_API_KEY.", 401
                ) from e
            except openai.PermissionDeniedError as e:
                raise LLMRejected(
                    "The API rejected the request (403). Check PLAINREAD_API_KEY and access to the model.",
                    403,
                ) from e
            except openai.NotFoundError as e:
                raise LLMRejected(
                    f"Model '{model}' not found (404). Check PLAINREAD_MODEL and PLAINREAD_BASE_URL.",
                    404,
                ) from e
            except (
                openai.APITimeoutError,
                openai.APIConnectionError,
                openai.RateLimitError,
                openai.InternalServerError,
            ) as e:
                if attempt >= retries:
                    raise LLMError(
                        f"The API failed after {attempt + 1} tries: {type(e).__name__}"
                    ) from e
                delay = RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)] + random.random()
                retry_after = _retry_after(e)
                if retry_after is not None:
                    delay = max(delay, retry_after)
                log.debug("retry %d after %s, waiting %.1fs", attempt + 1, type(e).__name__, delay)
                self.sleep(delay)
                attempt += 1
                continue
            except openai.APIStatusError as e:
                status = getattr(e, "status_code", None)
                if status and status >= 500 and attempt < retries:
                    self.sleep(RETRY_DELAYS[min(attempt, 4)] + random.random())
                    attempt += 1
                    continue
                raise LLMError(f"The API failed ({status}).") from e

            seconds = time.monotonic() - t0
            choice = resp.choices[0] if resp.choices else None
            text = strip_think(choice.message.content if choice and choice.message else "")
            u = getattr(resp, "usage", None)
            usage = {
                "prompt_tokens": getattr(u, "prompt_tokens", 0) or 0,
                "completion_tokens": getattr(u, "completion_tokens", 0) or 0,
                "seconds": round(seconds, 2),
                "finish_reason": getattr(choice, "finish_reason", None),
            }
            log.debug(
                "call model=%s in=%s out=%s %.1fs finish=%s",
                model,
                usage["prompt_tokens"],
                usage["completion_tokens"],
                seconds,
                usage["finish_reason"],
            )
            if (
                not text
                and usage["finish_reason"] == "length"
                and kwargs.get("max_tokens", 0) > 100
            ):
                log.warning(
                    "empty reply: the model used the whole output budget. A thinking model? "
                    "Set PLAINREAD_REASONING_EFFORT=none or PLAINREAD_MIN_OUTPUT_TOKENS."
                )
            self._maybe_unload(model)
            return text, usage

    def _maybe_unload(self, model: str) -> None:
        """Ollama only (opt-in): unload after every N calls. The next call loads it again."""
        every = self.settings.ollama_unload_every
        if not every:
            return
        with self.count_lock:
            self.done_calls += 1
            if self.done_calls % every:
                return
        root = (self.settings.base_url or "").rstrip("/").removesuffix("/v1")
        try:
            self.post(f"{root}/api/generate", {"model": model, "keep_alive": 0})
            log.debug("unloaded %s after %d calls", model, self.done_calls)
        except (OSError, ValueError) as e:  # not Ollama, or it is busy: carry on
            log.debug("unload failed: %s", type(e).__name__)


def _post_json(url: str, data: dict) -> None:
    req = urllib.request.Request(
        url, json.dumps(data).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()


def _err_text(e) -> str:
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        err = body.get("error", body)
        if isinstance(err, dict):
            return str(err.get("message") or err)
        return str(err)
    return str(e)


def _retry_after(e) -> float | None:
    resp = getattr(e, "response", None)
    headers = getattr(resp, "headers", None) or {}
    val = headers.get("retry-after") if hasattr(headers, "get") else None
    if not val:
        return None
    try:
        return float(val)
    except ValueError:
        return None
