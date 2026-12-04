import pytest

from plainread.config import ConfigError, load_settings

ENV = {
    "PLAINREAD_BASE_URL": "http://localhost:11434/v1",
    "PLAINREAD_API_KEY": "sekrit-key-123",
    "PLAINREAD_MODEL": "m1",
    "PLAINREAD_RPM": "10",
}


def test_env_loading():
    s = load_settings(env=ENV)
    assert s.model == "m1"
    assert s.rpm == 10
    assert s.base_url == "http://localhost:11434/v1"
    assert s.effective_judge_model == "m1"


def test_defaults():
    s = load_settings(env={})
    assert s.model == "gemma4:31b"
    assert s.context_tokens == 32768
    assert s.level == "B1"


def test_flags_override_env():
    s = load_settings(env=ENV, model="m2", rpm=None)
    assert s.model == "m2"
    assert s.rpm == 10


def test_missing_base_url():
    s = load_settings(env={"PLAINREAD_API_KEY": "x"})
    with pytest.raises(ConfigError, match="PLAINREAD_BASE_URL"):
        s.require_api()


def test_key_not_in_repr():
    s = load_settings(env=ENV)
    assert "sekrit" not in repr(s)
    assert "sekrit" not in str(s)
    assert "sekrit" not in str(s.public_dict())
    assert "localhost" not in str(s.public_dict())
    assert "***set***" in s.debug_env_line()


def test_bad_level():
    with pytest.raises(ConfigError):
        load_settings(env={}, level="C1")


def test_formats_string():
    s = load_settings(env={}, formats="epub, md,html")
    assert s.formats == ("epub", "md", "html")


def test_settings_hash_changes():
    a = load_settings(env=ENV).settings_hash()
    b = load_settings(env=ENV, level="A2").settings_hash()
    c = load_settings(env={**ENV, "PLAINREAD_API_KEY": "other"}).settings_hash()
    assert a != b
    assert a == c


def test_thinking_model_settings_default_to_old_behaviour():
    s = load_settings(env={})
    assert s.reasoning_effort is None
    assert s.output_budget(380) == 380
    assert s.memory_max_tokens == 1200
    # Unchanged defaults must not change the hash of runs saved before these settings.
    explicit = load_settings(env={"PLAINREAD_MAX_OUTPUT_FACTOR": "1.0"})
    assert explicit.settings_hash() == s.settings_hash()


def test_thinking_model_settings():
    s = load_settings(
        env={
            "PLAINREAD_REASONING_EFFORT": " NONE ",
            "PLAINREAD_MAX_OUTPUT_FACTOR": "1.5",
            "PLAINREAD_MIN_OUTPUT_TOKENS": "600",
            "PLAINREAD_MEMORY_MAX_TOKENS": "2000",
        }
    )
    assert s.reasoning_effort == "none"
    assert s.output_budget(200) == 600 and s.output_budget(1000) == 1500
    assert s.memory_max_tokens == 2000
    assert s.settings_hash() != load_settings(env={}).settings_hash()


@pytest.mark.parametrize(
    "env",
    [
        {"PLAINREAD_REASONING_EFFORT": "off"},
        {"PLAINREAD_MAX_OUTPUT_FACTOR": "0"},
        {"PLAINREAD_MIN_OUTPUT_TOKENS": "-1"},
        {"PLAINREAD_MEMORY_MAX_TOKENS": "0"},
    ],
)
def test_bad_thinking_model_settings(env):
    with pytest.raises(ConfigError):
        load_settings(env=env)
