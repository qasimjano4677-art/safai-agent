"""Tests for core.config and core.llm_gateway. No network, no real keys."""
from __future__ import annotations

import pytest

from core import config, llm_gateway
from core.exceptions import AllProvidersFailedError, LLMResponseFormatError

ENV_NAMES = [
    "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "GEMINI_MODEL",
    "GROQ_VISION_MODEL", "GROQ_TEXT_MODEL", "OPENROUTER_MODEL", "LLM_TIMEOUT_SECONDS",
    "STORAGE_BACKEND", "SQLITE_PATH", "SUPABASE_URL", "SUPABASE_KEY", "DEMO_MODE",
    "APP_BASE_URL", "OFFICER_PIN", "TELEGRAM_BOT_TOKEN",
]


class FakeAPIError(Exception):
    """Simple stand-in for an SDK error; _classify_error reads ``status_code``."""

    def __init__(self, status_code: int, message: str = "fake error") -> None:
        super().__init__(message)
        self.status_code = status_code


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Hermetic settings: no real secrets, all three keys set, no retry delay."""
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config, "_read_secret", lambda name: None)
    monkeypatch.setattr(llm_gateway, "_RETRY_DELAY_S", 0)
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key-1234")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key-1234")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key-1234")
    config.reset_settings_cache()
    llm_gateway.reset_cooldowns()
    yield
    config.reset_settings_cache()
    llm_gateway.reset_cooldowns()


def _patch(monkeypatch, gemini=None, compat=None):
    """Patch both call functions; each is a callable(**kwargs) -> str or raises."""
    calls = {"gemini": [], "groq": [], "openrouter": []}

    def fake_gemini(**kwargs):
        calls["gemini"].append(kwargs)
        return gemini(**kwargs)

    def fake_compat(**kwargs):
        calls[kwargs["provider"]].append(kwargs)
        return compat(**kwargs)

    monkeypatch.setattr(llm_gateway, "_call_gemini", fake_gemini)
    monkeypatch.setattr(llm_gateway, "_call_openai_compat", fake_compat)
    return calls


def _raise(exc):
    def inner(**kwargs):
        raise exc

    return inner


def _ok(text):
    return lambda **kwargs: text


# 1
def test_gemini_success(monkeypatch):
    calls = _patch(monkeypatch, gemini=_ok("hello"), compat=_raise(AssertionError("unused")))
    result = llm_gateway.generate_text("hi")
    assert result.provider == "gemini"
    assert result.model == config.get_settings().gemini_model
    assert result.text == "hello"
    assert result.latency_ms >= 0
    assert len(calls["gemini"]) == 1


# 2
def test_rate_limit_falls_back_and_cools_down(monkeypatch):
    calls = _patch(monkeypatch, gemini=_raise(FakeAPIError(429)), compat=_ok("from groq"))
    first = llm_gateway.generate_text("hi")
    assert first.provider == "groq"
    second = llm_gateway.generate_text("hi again")
    assert second.provider == "groq"
    assert len(calls["gemini"]) == 1  # skipped while cooling down
    gemini_status = llm_gateway.provider_status()[0]
    assert gemini_status["cooling_down"] is True
    assert 0 < gemini_status["seconds_left"] <= 60


# 3
def test_openrouter_is_last_resort(monkeypatch):
    def compat(**kwargs):
        if kwargs["provider"] == "groq":
            raise FakeAPIError(429)
        return "from openrouter"

    _patch(monkeypatch, gemini=_raise(FakeAPIError(429)), compat=compat)
    result = llm_gateway.generate_text("hi")
    assert result.provider == "openrouter"
    assert result.model == config.get_settings().openrouter_model


# 4
def test_all_fail_lists_every_provider(monkeypatch):
    _patch(monkeypatch, gemini=_raise(FakeAPIError(500)), compat=_raise(FakeAPIError(429)))
    with pytest.raises(AllProvidersFailedError) as info:
        llm_gateway.generate_text("hi")
    for name in ("gemini", "groq", "openrouter"):
        assert name in info.value.detail


# 5
def test_no_keys_raises(monkeypatch):
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name)
    config.reset_settings_cache()
    _patch(monkeypatch, gemini=_raise(AssertionError("unused")), compat=_raise(AssertionError("unused")))
    with pytest.raises(AllProvidersFailedError) as info:
        llm_gateway.generate_text("hi")
    assert "not_configured" in info.value.detail
    assert all(not s["configured"] for s in llm_gateway.provider_status())


# 6
def test_json_mode_bad_format_falls_through(monkeypatch):
    calls = _patch(monkeypatch, gemini=_ok("sorry, no json here"), compat=_ok('{"ok": true}'))
    result = llm_gateway.generate_text("give json", json_mode=True)
    assert result.provider == "groq"
    assert llm_gateway.parse_json(result.text) == {"ok": True}
    assert calls["gemini"][0]["prompt"].endswith("Respond with valid JSON only.")
    assert llm_gateway.provider_status()[0]["cooling_down"] is False  # bad_format: no cooldown


# 7
def test_analyze_image_passes_image_and_uses_vision_model(monkeypatch):
    calls = _patch(monkeypatch, gemini=_raise(FakeAPIError(429)), compat=_ok('{"is_waste": true}'))
    result = llm_gateway.analyze_image(b"\xff\xd8fake", "image/jpeg", "what is this?")
    assert result.provider == "groq"
    assert result.model == config.get_settings().groq_vision_model
    assert calls["gemini"][0]["image"] == (b"\xff\xd8fake", "image/jpeg")
    assert calls["groq"][0]["image"] == (b"\xff\xd8fake", "image/jpeg")
    assert calls["groq"][0]["model"] == config.get_settings().groq_vision_model


def test_groq_uses_text_model_for_text(monkeypatch):
    _patch(monkeypatch, gemini=_raise(FakeAPIError(429)), compat=_ok("x"))
    result = llm_gateway.generate_text("hi")
    assert result.model == config.get_settings().groq_text_model


# 8
def test_parse_json_variants():
    assert llm_gateway.parse_json('{"a": 1}') == {"a": 1}
    assert llm_gateway.parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert llm_gateway.parse_json('Sure! Here it is: {"a": {"b": 2}} Hope that helps.') == {"a": {"b": 2}}
    assert llm_gateway.parse_json('<think>hmm</think>{"a": 1}') == {"a": 1}
    with pytest.raises(LLMResponseFormatError):
        llm_gateway.parse_json("[1, 2, 3]")
    with pytest.raises(LLMResponseFormatError):
        llm_gateway.parse_json("total garbage")
    with pytest.raises(LLMResponseFormatError):
        llm_gateway.parse_json("")


# 9
def test_auth_error_long_cooldown(monkeypatch):
    _patch(monkeypatch, gemini=_raise(FakeAPIError(401)), compat=_ok("from groq"))
    result = llm_gateway.generate_text("hi")
    assert result.provider == "groq"
    status = llm_gateway.provider_status()[0]
    assert status["cooling_down"] is True
    assert status["seconds_left"] > 3000


def test_server_error_retries_once_then_succeeds(monkeypatch):
    state = {"n": 0}

    def flaky(**kwargs):
        state["n"] += 1
        if state["n"] == 1:
            raise FakeAPIError(503, "overloaded")
        return "recovered"

    _patch(monkeypatch, gemini=flaky, compat=_raise(AssertionError("unused")))
    assert llm_gateway.generate_text("hi").provider == "gemini"
    assert state["n"] == 2


def test_empty_image_rejected():
    from core.exceptions import InvalidImageError

    with pytest.raises(InvalidImageError):
        llm_gateway.analyze_image(b"", "image/jpeg", "prompt")


def test_classify_error():
    classify = llm_gateway._classify_error
    assert classify(FakeAPIError(429)) == "rate_limit"
    assert classify(FakeAPIError(503)) == "server"
    assert classify(FakeAPIError(404)) == "not_found"
    assert classify(FakeAPIError(400, "API key not valid")) == "auth"
    assert classify(FakeAPIError(400, "bad field")) == "bad_request"
    assert classify(ValueError("x")) == "unknown"

    class APITimeoutError(Exception):
        pass

    assert classify(APITimeoutError()) == "timeout"


# 10
def test_settings_env_and_defaults(monkeypatch):
    monkeypatch.setenv("GROQ_TEXT_MODEL", "my/custom-model")
    monkeypatch.setenv("GEMINI_API_KEY", "changeme")  # placeholder counts as unset
    config.reset_settings_cache()
    s = config.get_settings()
    assert s.groq_text_model == "my/custom-model"
    assert s.gemini_api_key is None
    assert s.storage_backend == "sqlite"
    assert s.llm_timeout_seconds == 30
    assert s.demo_mode is True
    assert s.nearby_radius_m == 1000


def test_settings_bool_parsing(monkeypatch):
    for raw, expected in [("1", True), ("YES", True), ("On", True), ("off", False), ("0", False)]:
        monkeypatch.setenv("DEMO_MODE", raw)
        config.reset_settings_cache()
        assert config.get_settings().demo_mode is expected


def test_settings_bad_int_falls_back(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "abc")
    config.reset_settings_cache()
    assert config.get_settings().llm_timeout_seconds == 30


def test_supabase_without_credentials_falls_back_to_sqlite(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "supabase")
    config.reset_settings_cache()
    assert config.get_settings().storage_backend == "sqlite"
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "service-key-9999")
    config.reset_settings_cache()
    assert config.get_settings().storage_backend == "supabase"


def test_repr_masks_keys():
    text = repr(config.get_settings())
    assert "gem-key-1234" not in text and "****1234" in text
    assert "groq-key-1234" not in text and "or-key-1234" not in text


def test_require_any_llm_key(monkeypatch):
    config.require_any_llm_key(config.get_settings())  # keys present: no error
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name)
    config.reset_settings_cache()
    with pytest.raises(config.ConfigError):
        config.require_any_llm_key(config.get_settings())
