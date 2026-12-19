"""Visitor's own API key, isolation between visitors, usage monitoring, key test."""
from __future__ import annotations

import contextvars
import threading

from core import config, llm_gateway


class RateLimited(Exception):
    status_code = 429


class BadKey(Exception):
    status_code = 401


def _limited(**kw):
    raise RateLimited()


def test_visitor_key_used_only_after_app_keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "app-key-1")
    config.reset_settings_cache()
    used = []

    def fake(**kw):
        used.append(kw["api_key"])
        if kw["api_key"] == "app-key-1":
            raise RateLimited()
        return "OK"

    monkeypatch.setattr(llm_gateway, "_call_gemini", fake)
    llm_gateway.set_session_keys({"gemini": "visitor-key-123456"})
    resp = llm_gateway.generate_text("hi")
    assert resp.provider == "gemini" and used == ["app-key-1", "visitor-key-123456"]
    stats = llm_gateway.usage_stats()["gemini"]
    assert stats["ok"] == 1 and stats["rate_limited"] == 1 and stats["personal_ok"] == 1


def test_visitor_key_alone_rescues_app(monkeypatch):
    monkeypatch.setattr(llm_gateway, "_call_openai_compat", lambda **kw: "from groq " + kw["api_key"][:4])
    llm_gateway.set_session_keys({"groq": "gsk_visitor_000000"})
    assert llm_gateway.generate_text("hi").text.startswith("from groq gsk_")
    assert llm_gateway.provider_status()[1]["personal_key"] is True


def test_keys_are_isolated_between_visitors(monkeypatch):
    """Each Streamlit session runs in its own thread/context: keys must not leak."""
    seen = {}
    monkeypatch.setattr(llm_gateway, "_call_gemini", lambda **kw: kw["api_key"])

    def visitor(name, key):
        def run():
            llm_gateway.set_session_keys({"gemini": key} if key else {})
            try:
                seen[name] = llm_gateway.generate_text("hi").text
            except llm_gateway.AllProvidersFailedError:
                seen[name] = None
        contextvars.Context().run(run)

    threads = [threading.Thread(target=visitor, args=("alice", "alice-key-123456")),
               threading.Thread(target=visitor, args=("bob", None))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert seen == {"alice": "alice-key-123456", "bob": None}


def test_visitor_key_never_in_errors_or_status(monkeypatch):
    monkeypatch.setattr(llm_gateway, "_call_gemini", _limited)
    llm_gateway.set_session_keys({"gemini": "SECRET-visitor-key-999"})
    try:
        llm_gateway.generate_text("hi")
    except llm_gateway.AllProvidersFailedError as exc:
        assert "SECRET" not in exc.detail and ":user-" in exc.detail
    assert "SECRET" not in str(llm_gateway.provider_status())


def test_all_unavailable(monkeypatch):
    assert llm_gateway.all_unavailable() is True  # no keys at all
    monkeypatch.setenv("GROQ_API_KEY", "g1")
    config.reset_settings_cache()
    assert llm_gateway.all_unavailable() is False
    monkeypatch.setattr(llm_gateway, "_call_openai_compat", _limited)
    try:
        llm_gateway.generate_text("hi")
    except llm_gateway.AllProvidersFailedError:
        pass
    assert llm_gateway.all_unavailable() is True  # only key is cooling down


def test_test_key(monkeypatch):
    monkeypatch.setattr(llm_gateway, "_call_gemini", lambda **kw: "OK")
    assert llm_gateway.test_key("gemini", "good-key-1234567")[0] is True
    monkeypatch.setattr(llm_gateway, "_call_gemini", lambda **kw: (_ for _ in ()).throw(BadKey()))
    ok, msg = llm_gateway.test_key("gemini", "bad-key-12345678")
    assert ok is False and "rejected" in msg
    assert llm_gateway.test_key("gemini", "short")[0] is False
    assert llm_gateway.test_key("unknown", "x" * 20)[0] is False


def test_bad_provider_names_ignored():
    llm_gateway.set_session_keys({"evil": "x" * 20, "gemini": "   "})
    assert llm_gateway._session_keys.get() == {}
