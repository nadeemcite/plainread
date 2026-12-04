"""Settings from env vars, .env and CLI flags. Flags > env > defaults."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

LEVELS = ("A2", "B1", "B2")

LEVEL_RULES = {
    "A2": (
        "Use mostly the 1,500 most common English words. Sentences of 8-12 words. "
        "Explain any needed hard word with a few easy words the first time. Avoid idioms, "
        "phrasal verbs that are hard to guess, and the passive voice."
    ),
    "B1": (
        "Use mostly the 3,000 most common English words. Sentences of 10-16 words. "
        "Replace idioms and old-fashioned phrases with plain ones. Use the passive voice "
        "only when needed."
    ),
    "B2": (
        "Use common words but keep some richer vocabulary when the meaning is clear from "
        "context. Sentences up to about 20 words. Keep some of the author's style."
    ),
}

LANGUAGES = {
    "en": "English",
    "hi": "Hindi",
    "hi-latn": "Hinglish",  # Hindi in Roman letters (see rewrite.HINGLISH_RULE)
    "ur": "Urdu",
    "bn": "Bengali",
    "vi": "Vietnamese",
    "th": "Thai",
    "id": "Indonesian",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "pt": "Portuguese",
    "ar": "Arabic",
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
}

# Other names people type for a language code.
LANGUAGE_ALIASES = {"hinglish": "hi-latn", "hi-latin": "hi-latn", "hi_latn": "hi-latn"}

FORMATS = ("epub", "md", "html", "pdf")
VERSE_MODES = ("keep", "rewrite", "both")
REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high")


class ConfigError(Exception):
    """Bad or missing configuration. CLI maps this to exit code 2."""


@dataclass
class Settings:
    base_url: str | None = None
    api_key: str | None = field(default=None, repr=False)
    model: str = "gemma4:31b"
    judge_model: str | None = None
    context_tokens: int = 32768
    temperature: float = 0.3
    timeout: float = 300.0
    rpm: int = 0
    price_in: float = 0.0
    price_out: float = 0.0
    # Thinking ("reasoning") models. The defaults send nothing new and change no budget.
    reasoning_effort: str | None = None  # sent as `reasoning_effort` when set
    max_output_factor: float = 1.0  # multiplies the output budget of a rewrite call
    min_output_tokens: int = 0  # no call gets a smaller output budget than this
    memory_max_tokens: int = 1200  # output budget of the memory update call
    # Ollama only: unload the model after every N calls so its cache memory is freed.
    ollama_unload_every: int = 0

    level: str = "B1"
    lang: str | None = None
    # Translation only: keep important words (key terms) in English, in Latin letters.
    keep_terms: bool = False
    formats: tuple[str, ...] = ("epub", "md")
    max_chunk_tokens: int = 1500
    verse: str = "both"
    keep_all: bool = False
    llm_judge: bool = False
    blocklist_file: Path | None = None
    tokens_per_sec: float = 25.0

    # Check thresholds (section 9), configurable.
    ratio_en: tuple[float, float] = (0.6, 1.6)
    ratio_tr: tuple[float, float] = (0.4, 2.5)
    ratio_block: tuple[float, float] = (0.3, 2.5)

    def __repr__(self) -> str:  # never show the key
        fields = asdict(self)
        fields["api_key"] = "***set***" if self.api_key else None
        inner = ", ".join(f"{k}={v!r}" for k, v in fields.items())
        return f"Settings({inner})"

    def output_budget(self, tokens: int) -> int:
        """max_tokens for a rewrite call, with the configured headroom."""
        return max(int(tokens * self.max_output_factor), self.min_output_tokens)

    @property
    def effective_judge_model(self) -> str:
        return self.judge_model or self.model

    @property
    def language_name(self) -> str:
        if not self.lang:
            return "English"
        return LANGUAGES.get(self.lang, self.lang)

    @property
    def translating(self) -> bool:
        return bool(self.lang) and self.lang != "en"

    def require_api(self) -> None:
        missing = [
            name
            for name, val in (
                ("PLAINREAD_BASE_URL", self.base_url),
                ("PLAINREAD_API_KEY", self.api_key),
            )
            if not val
        ]
        if missing:
            raise ConfigError(
                f"Missing {', '.join(missing)}. Copy .env.example to .env and fill it in."
            )

    def settings_hash(self, prompt_versions: dict[str, int] | None = None) -> str:
        """Hash of settings that change the output. No secrets, no URL."""
        data = {
            "model": self.model,
            "judge_model": self.effective_judge_model,
            "level": self.level,
            "lang": self.lang,
            "max_chunk_tokens": self.max_chunk_tokens,
            "verse": self.verse,
            "keep_all": self.keep_all,
            "llm_judge": self.llm_judge,
            "temperature": self.temperature,
            "prompts": prompt_versions or {},
        }
        if self.keep_terms:  # only when on, so older saved runs keep their hash
            data["keep_terms"] = True
        for name in (
            "reasoning_effort",
            "max_output_factor",
            "min_output_tokens",
            "memory_max_tokens",
        ):
            value = getattr(self, name)
            if value != getattr(type(self), name):
                data[name] = value
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    def public_dict(self) -> dict:
        """Safe to write to disk: no key, no base URL."""
        d = asdict(self)
        d.pop("api_key", None)
        d.pop("base_url", None)
        d["blocklist_file"] = str(self.blocklist_file) if self.blocklist_file else None
        return d

    def debug_env_line(self) -> str:
        return f"PLAINREAD_API_KEY={'***set***' if self.api_key else '***missing***'}"


def _env_num(env: dict, name: str, cast, default):
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        return cast(raw)
    except ValueError as e:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from e


def load_settings(
    env: dict[str, str] | None = None, load_dotenv_file: bool = True, **overrides
) -> Settings:
    """Build Settings. `overrides` are CLI flags; None values are ignored."""
    if env is None:
        if load_dotenv_file:
            from dotenv import load_dotenv

            load_dotenv(Path.cwd() / ".env", override=False)
        env = dict(os.environ)

    s = Settings(
        base_url=env.get("PLAINREAD_BASE_URL") or None,
        api_key=env.get("PLAINREAD_API_KEY") or None,
        model=env.get("PLAINREAD_MODEL") or "gemma4:31b",
        judge_model=env.get("PLAINREAD_JUDGE_MODEL") or None,
        context_tokens=_env_num(env, "PLAINREAD_CONTEXT_TOKENS", int, 32768),
        temperature=_env_num(env, "PLAINREAD_TEMPERATURE", float, 0.3),
        timeout=_env_num(env, "PLAINREAD_TIMEOUT", float, 300.0),
        rpm=_env_num(env, "PLAINREAD_RPM", int, 0),
        price_in=_env_num(env, "PLAINREAD_PRICE_IN", float, 0.0),
        price_out=_env_num(env, "PLAINREAD_PRICE_OUT", float, 0.0),
        reasoning_effort=env.get("PLAINREAD_REASONING_EFFORT") or None,
        max_output_factor=_env_num(env, "PLAINREAD_MAX_OUTPUT_FACTOR", float, 1.0),
        min_output_tokens=_env_num(env, "PLAINREAD_MIN_OUTPUT_TOKENS", int, 0),
        memory_max_tokens=_env_num(env, "PLAINREAD_MEMORY_MAX_TOKENS", int, 1200),
        ollama_unload_every=_env_num(env, "PLAINREAD_OLLAMA_UNLOAD_EVERY", int, 0),
    )
    for key, val in overrides.items():
        if val is None:
            continue
        if not hasattr(s, key):
            raise ConfigError(f"Unknown setting {key}")
        setattr(s, key, val)

    if isinstance(s.formats, str):
        s.formats = tuple(f.strip().lower() for f in s.formats.split(",") if f.strip())
    validate(s)
    return s


def validate(s: Settings) -> None:
    s.level = s.level.upper()
    if s.level not in LEVELS:
        raise ConfigError(f"--level must be one of {', '.join(LEVELS)}, got {s.level!r}")
    bad = [f for f in s.formats if f not in FORMATS]
    if bad:
        raise ConfigError(f"Unknown format(s): {', '.join(bad)}. Use any of {', '.join(FORMATS)}")
    if s.verse not in VERSE_MODES:
        raise ConfigError(f"--verse must be one of {', '.join(VERSE_MODES)}")
    if s.reasoning_effort:
        s.reasoning_effort = s.reasoning_effort.strip().lower()
        if s.reasoning_effort not in REASONING_EFFORTS:
            raise ConfigError(
                f"PLAINREAD_REASONING_EFFORT must be one of {', '.join(REASONING_EFFORTS)}, "
                f"got {s.reasoning_effort!r}"
            )
    if s.max_output_factor <= 0:
        raise ConfigError("PLAINREAD_MAX_OUTPUT_FACTOR must be more than 0")
    if s.min_output_tokens < 0:
        raise ConfigError("PLAINREAD_MIN_OUTPUT_TOKENS must be 0 or more")
    if s.memory_max_tokens < 1:
        raise ConfigError("PLAINREAD_MEMORY_MAX_TOKENS must be 1 or more")
    if s.ollama_unload_every < 0:
        raise ConfigError("PLAINREAD_OLLAMA_UNLOAD_EVERY must be 0 or more")
    if s.max_chunk_tokens < 100:
        raise ConfigError("--max-chunk-tokens must be at least 100")
    if s.lang:
        s.lang = s.lang.strip().lower()
        s.lang = LANGUAGE_ALIASES.get(s.lang, s.lang)
    if s.keep_terms and not s.translating:
        raise ConfigError("--keep-terms only works with --lang (a translation)")
