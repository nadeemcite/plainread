from types import SimpleNamespace

import openai
import pytest

try:  # openai 3.x uses httpx2, older versions use httpx
    import httpx2 as httpx
except ImportError:  # pragma: no cover
    import httpx

from plainread.config import load_settings
from plainread.llm import ContextTooLong, LLMClient, LLMError, LLMRejected, RateLimiter

REQ = httpx.Request("POST", "http://localhost/v1/chat/completions")


def _resp(status, headers=None):
    return httpx.Response(status, request=REQ, headers=headers or {})


def ok(text="hi"):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason="stop")],
        usage=SimpleNamespace(prompt_tokens=5, completion_tokens=2),
    )


class FakeOpenAI:
    def __init__(self, effects):
        self.effects = list(effects)
        self.kwargs = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.kwargs.append(kw)
        e = self.effects.pop(0)
        if isinstance(e, Exception):
            raise e
        return e


def client(effects, **env):
    s = load_settings(
        env={"PLAINREAD_BASE_URL": "http://localhost/v1", "PLAINREAD_API_KEY": "k", **env}
    )
    sleeps = []
    c = LLMClient(s, client=FakeOpenAI(effects), sleep=sleeps.append)
    return c, sleeps


def test_retry_429_twice_then_ok():
    rl = openai.RateLimitError("slow down", response=_resp(429, {"retry-after": "7"}), body=None)
    c, sleeps = client([rl, rl, ok("<think>x</think> done")])
    text, usage = c.chat([{"role": "user", "content": "x"}])
    assert text == "done"
    assert len(sleeps) == 2 and sleeps[0] >= 7  # Retry-After respected
    assert usage["prompt_tokens"] == 5


def test_backoff_and_give_up():
    err = openai.APIConnectionError(request=REQ)
    c, sleeps = client([err] * 6)
    with pytest.raises(LLMError):
        c.chat([{"role": "user", "content": "x"}])
    assert [int(s) for s in sleeps] == [2, 4, 8, 16, 32]


def test_no_retry_on_401_404():
    e401 = openai.AuthenticationError("bad key", response=_resp(401), body=None)
    c, sleeps = client([e401])
    with pytest.raises(LLMRejected, match="PLAINREAD_API_KEY"):
        c.chat([{"role": "user", "content": "x"}])
    assert sleeps == []
    e404 = openai.NotFoundError("no model", response=_resp(404), body=None)
    c, _ = client([e404])
    with pytest.raises(LLMRejected, match="PLAINREAD_MODEL"):
        c.chat([{"role": "user", "content": "x"}], model="nope")


def test_context_too_long():
    e = openai.BadRequestError(
        "err",
        response=_resp(400),
        body={"error": {"message": "This model's maximum context length is 8192 tokens"}},
    )
    c, _ = client([e])
    with pytest.raises(ContextTooLong):
        c.chat([{"role": "user", "content": "x"}])


def test_json_mode_fallback():
    e = openai.BadRequestError(
        "err", response=_resp(400), body={"error": {"message": "response_format is not supported"}}
    )
    c, _ = client([e, ok("{}")])
    c.chat([{"role": "user", "content": "x"}], json_mode=True)
    assert "response_format" in c.client.kwargs[0] and "response_format" not in c.client.kwargs[1]
    assert c.supports_json is False


def test_rate_limiter():
    t = [0.0]
    slept = []

    def sleep(d):
        slept.append(d)
        t[0] += d

    rl = RateLimiter(2, clock=lambda: t[0], sleep=sleep)
    for _ in range(4):
        rl.acquire()
    assert sum(slept) >= 59  # 2 per minute: the 3rd and 4th wait


def test_key_not_logged(caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    c, _ = client([ok()], PLAINREAD_API_KEY="sk-hidden-42")
    c.chat([{"role": "user", "content": "x"}])
    assert "sk-hidden-42" not in caplog.text


def test_requests_ask_for_a_non_streamed_reply():
    # Some OpenAI-compatible routers stream when "stream" is missing.
    c, _ = client([ok("done")])
    c.chat([{"role": "user", "content": "x"}])
    assert c.client.kwargs[0]["stream"] is False


def test_reasoning_effort_sent_only_when_set():
    c, _ = client([ok()])
    c.chat([{"role": "user", "content": "x"}], max_tokens=50)
    assert "reasoning_effort" not in c.client.kwargs[0]
    assert c.client.kwargs[0]["max_tokens"] == 50
    c, _ = client([ok()], PLAINREAD_REASONING_EFFORT="None")
    c.chat([{"role": "user", "content": "x"}])
    assert c.client.kwargs[0]["reasoning_effort"] == "none"


def test_reasoning_effort_fallback():
    e = openai.BadRequestError(
        "err", response=_resp(400), body={"error": {"message": "unknown field reasoning_effort"}}
    )
    c, _ = client([e, ok("done")], PLAINREAD_REASONING_EFFORT="none")
    assert c.chat([{"role": "user", "content": "x"}])[0] == "done"
    assert "reasoning_effort" not in c.client.kwargs[1]
    assert c.supports_reasoning is False


def test_min_output_tokens_floor():
    c, _ = client([ok()], PLAINREAD_MIN_OUTPUT_TOKENS="4000")
    c.chat([{"role": "user", "content": "x"}], max_tokens=60)
    assert c.client.kwargs[0]["max_tokens"] == 4000


def test_temperature_is_always_sent():
    # Some local models default to 1.0 when the field is missing.
    c, _ = client([ok(), ok()])
    c.chat([{"role": "user", "content": "x"}])
    c.chat([{"role": "user", "content": "x"}], temperature=0.0)
    assert [k["temperature"] for k in c.client.kwargs] == [0.3, 0.0]


@pytest.mark.parametrize(
    "raw",
    [
        "<think>a</think>done",
        "<thought>a</thought>done",
        "<|channel>thought\nplan<channel|>done",
    ],
)
def test_leftover_thinking_is_stripped(raw):
    c, _ = client([ok(raw)])
    assert c.chat([{"role": "user", "content": "x"}])[0] == "done"


def test_empty_length_reply_warns(caplog):
    r = ok("")
    r.choices[0].finish_reason = "length"
    c, _ = client([r])
    c.chat([{"role": "user", "content": "x"}], max_tokens=500)
    assert "output budget" in caplog.text


def test_ollama_unload_every_n_calls():
    c, _ = client([ok()] * 5, PLAINREAD_OLLAMA_UNLOAD_EVERY="2", PLAINREAD_MODEL="m")
    posts = []
    c.post = lambda url, data: posts.append((url, data))
    for _ in range(5):
        c.chat([{"role": "user", "content": "x"}])
    assert posts == [("http://localhost/api/generate", {"model": "m", "keep_alive": 0})] * 2


def test_ollama_unload_is_off_by_default_and_failures_are_ignored():
    c, _ = client([ok()])
    c.post = lambda url, data: pytest.fail("must not be called")
    c.chat([{"role": "user", "content": "x"}])

    def refuse(url, data):
        raise OSError("not ollama")

    c, _ = client([ok("done")], PLAINREAD_OLLAMA_UNLOAD_EVERY="1")
    c.post = refuse
    assert c.chat([{"role": "user", "content": "x"}])[0] == "done"
