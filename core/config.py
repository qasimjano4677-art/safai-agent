"""Application settings for Safai Agent.

Values are looked up in this order: ``st.secrets``, then environment variables,
then the defaults below. A missing LLM key never crashes the app; that provider
is simply skipped by the gateway.

This is the only module (besides app.py, ui_helpers.py and pages/) that may
touch Streamlit, and it does so lazily and defensively.
"""
from __future__ import annotations

import functools
import logging
import os
from dataclasses import dataclass, fields
from typing import Optional

from core.exceptions import ConfigError

logger = logging.getLogger(__name__)

# Model IDs checked on 2026-12-18 (see docs/LLM_GATEWAY.md). Override via secrets.
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_GROQ_VISION_MODEL = "qwen/qwen3.8-27b"
DEFAULT_GROQ_TEXT_MODEL = "openai/gpt-oss-120b"
DEFAULT_OPENROUTER_MODEL = "google/gemma-4-31b-it:free"

DEFAULT_TIMEOUT_S = 30
DEFAULT_SQLITE_PATH = "safai.db"
DEFAULT_APP_BASE_URL = "http://localhost:8501"
DEFAULT_NOMINATIM_UA = "SafaiAgent/1.0 (hackathon project)"
DEFAULT_OFFICER_PIN = "1234"
DEFAULT_MAX_REPORTS = 5
DEFAULT_DUPLICATE_RADIUS_M = 50
DEFAULT_NEARBY_RADIUS_M = 1000
DEFAULT_SMTP_HOST = "smtp.gmail.com"
DEFAULT_SMTP_PORT = 587
DEFAULT_MAIL_FROM_NAME = "Safai Agent"
DEFAULT_ESCALATION_HOURS = 48
DEFAULT_CLEANUP_MIN_CONFIDENCE = 0.6

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})
_PLACEHOLDERS = frozenset({"", "changeme"})
_SECRET_FIELDS = frozenset(
    {
        "gemini_api_key",
        "groq_api_key",
        "openrouter_api_key",
        "supabase_key",
        "telegram_bot_token",
        "officer_pin",
        "smtp_password",
    }
)


def _mask(value: Optional[str]) -> str:
    """Mask a secret for display: 'abcdef1234' -> '****1234'."""
    if not value:
        return "None"
    return "****" + value[-4:] if len(value) > 4 else "****"


@dataclass(frozen=True, repr=False)
class Settings:
    """Immutable application settings (see contract section 8)."""

    gemini_api_key: Optional[str]
    groq_api_key: Optional[str]
    openrouter_api_key: Optional[str]
    gemini_model: str
    groq_vision_model: str
    groq_text_model: str
    openrouter_model: str
    llm_timeout_seconds: int
    storage_backend: str
    sqlite_path: str
    supabase_url: Optional[str]
    supabase_key: Optional[str]
    telegram_bot_token: Optional[str]
    telegram_chat_id: Optional[str]
    demo_mode: bool
    demo_department_email: Optional[str]
    app_base_url: str
    nominatim_user_agent: str
    officer_pin: str
    max_reports_per_phone_per_day: int
    duplicate_radius_m: int
    nearby_radius_m: int
    # v1.1: automatic email dispatch, escalation and cleanup verification
    smtp_host: str
    smtp_port: int
    smtp_user: Optional[str]
    smtp_password: Optional[str]
    mail_from_name: str
    escalation_hours: int
    cleanup_min_confidence: float

    def __repr__(self) -> str:
        """Readable representation that never shows secret values."""
        parts = []
        for f in fields(self):
            value = getattr(self, f.name)
            shown = _mask(value) if f.name in _SECRET_FIELDS else repr(value)
            parts.append(f"{f.name}={shown}")
        return f"Settings({', '.join(parts)})"


def _clean(value: object) -> Optional[str]:
    """Return a stripped string, or None for empty / 'changeme' placeholders."""
    if value is None:
        return None
    text = str(value).strip()
    return None if text.lower() in _PLACEHOLDERS else text


def _read_secret(name: str) -> Optional[str]:
    """Read one value from st.secrets; never raises.

    st.secrets raises when no secrets.toml exists (local runs, pytest), so every
    access is wrapped. Streamlit is imported lazily.
    """
    try:
        import streamlit as st

        return _clean(st.secrets.get(name))
    except Exception:  # noqa: BLE001 - st.secrets can raise many error types
        return None


def _lookup(name: str) -> Optional[str]:
    """Look up an UPPER_CASE name: st.secrets first, then os.environ."""
    secret = _read_secret(name)
    if secret is not None:
        return secret
    return _clean(os.environ.get(name))


def _str(name: str, default: str) -> str:
    """String setting with a default."""
    value = _lookup(name)
    return value if value is not None else default


def _as_bool(value: Optional[str], default: bool) -> bool:
    """Parse '1/true/yes/on' (True) and '0/false/no/off' (False), case-insensitive."""
    if value is None:
        return default
    lowered = value.strip().lower()
    if lowered in _TRUE:
        return True
    if lowered in _FALSE:
        return False
    logger.warning("Unrecognised boolean value; using default %s.", default)
    return default


def _as_int(value: Optional[str], default: int, name: str = "setting") -> int:
    """Parse a positive int, falling back to ``default`` (with a warning) on bad input."""
    if value is None:
        return default
    try:
        parsed = int(str(value).strip())
    except ValueError:
        logger.warning("%s is not a valid integer; using default %s.", name, default)
        return default
    if parsed <= 0:
        logger.warning("%s must be positive; using default %s.", name, default)
        return default
    return parsed


def _as_fraction(value: Optional[str], default: float, name: str = "setting") -> float:
    """Parse a number between 0 and 1, falling back to ``default`` on bad input."""
    if value is None:
        return default
    try:
        parsed = float(str(value).strip())
    except ValueError:
        logger.warning("%s is not a valid number; using default %s.", name, default)
        return default
    if not 0.0 <= parsed <= 1.0:
        logger.warning("%s must be between 0 and 1; using default %s.", name, default)
        return default
    return parsed


def _validated_backend() -> str:
    """Resolve storage_backend, falling back to sqlite when misconfigured."""
    backend = _str("STORAGE_BACKEND", "sqlite").lower()
    if backend not in {"sqlite", "supabase"}:
        logger.warning("STORAGE_BACKEND must be 'sqlite' or 'supabase'; using sqlite.")
        return "sqlite"
    if backend == "supabase" and not (_lookup("SUPABASE_URL") and _lookup("SUPABASE_KEY")):
        logger.warning("Supabase selected but URL/key missing; falling back to sqlite.")
        return "sqlite"
    return backend


@functools.lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Build the cached Settings object.

    Returns:
        The frozen Settings instance.
    """
    return Settings(
        gemini_api_key=_lookup("GEMINI_API_KEY"),
        groq_api_key=_lookup("GROQ_API_KEY"),
        openrouter_api_key=_lookup("OPENROUTER_API_KEY"),
        gemini_model=_str("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
        groq_vision_model=_str("GROQ_VISION_MODEL", DEFAULT_GROQ_VISION_MODEL),
        groq_text_model=_str("GROQ_TEXT_MODEL", DEFAULT_GROQ_TEXT_MODEL),
        openrouter_model=_str("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL),
        llm_timeout_seconds=_as_int(
            _lookup("LLM_TIMEOUT_SECONDS"), DEFAULT_TIMEOUT_S, "LLM_TIMEOUT_SECONDS"
        ),
        storage_backend=_validated_backend(),
        sqlite_path=_str("SQLITE_PATH", DEFAULT_SQLITE_PATH),
        supabase_url=_lookup("SUPABASE_URL"),
        supabase_key=_lookup("SUPABASE_KEY"),
        telegram_bot_token=_lookup("TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=_lookup("TELEGRAM_CHAT_ID"),
        demo_mode=_as_bool(_lookup("DEMO_MODE"), True),
        demo_department_email=_lookup("DEMO_DEPARTMENT_EMAIL"),
        app_base_url=_str("APP_BASE_URL", DEFAULT_APP_BASE_URL),
        nominatim_user_agent=_str("NOMINATIM_USER_AGENT", DEFAULT_NOMINATIM_UA),
        officer_pin=_str("OFFICER_PIN", DEFAULT_OFFICER_PIN),
        max_reports_per_phone_per_day=_as_int(
            _lookup("MAX_REPORTS_PER_PHONE_PER_DAY"),
            DEFAULT_MAX_REPORTS,
            "MAX_REPORTS_PER_PHONE_PER_DAY",
        ),
        duplicate_radius_m=_as_int(
            _lookup("DUPLICATE_RADIUS_M"), DEFAULT_DUPLICATE_RADIUS_M, "DUPLICATE_RADIUS_M"
        ),
        nearby_radius_m=_as_int(
            _lookup("NEARBY_RADIUS_M"), DEFAULT_NEARBY_RADIUS_M, "NEARBY_RADIUS_M"
        ),
        smtp_host=_str("SMTP_HOST", DEFAULT_SMTP_HOST),
        smtp_port=_as_int(_lookup("SMTP_PORT"), DEFAULT_SMTP_PORT, "SMTP_PORT"),
        smtp_user=_lookup("SMTP_USER"),
        smtp_password=_lookup("SMTP_PASSWORD"),
        mail_from_name=_str("MAIL_FROM_NAME", DEFAULT_MAIL_FROM_NAME),
        escalation_hours=_as_int(
            _lookup("ESCALATION_HOURS"), DEFAULT_ESCALATION_HOURS, "ESCALATION_HOURS"
        ),
        cleanup_min_confidence=_as_fraction(
            _lookup("CLEANUP_MIN_CONFIDENCE"),
            DEFAULT_CLEANUP_MIN_CONFIDENCE,
            "CLEANUP_MIN_CONFIDENCE",
        ),
    )


def reset_settings_cache() -> None:
    """Clear the cached Settings (tests change env vars between cases)."""
    get_settings.cache_clear()


def require_any_llm_key(settings: Settings) -> None:
    """Ensure at least one LLM provider key is configured.

    Args:
        settings: The settings to check.

    Raises:
        ConfigError: If no Gemini, Groq or OpenRouter key is set.
    """
    if not (settings.gemini_api_key or settings.groq_api_key or settings.openrouter_api_key):
        raise ConfigError(
            "No LLM API key configured. Set GEMINI_API_KEY, GROQ_API_KEY or "
            "OPENROUTER_API_KEY in secrets or environment variables."
        )
