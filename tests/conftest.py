"""Shared test fixtures: hermetic settings, temp SQLite, no network, fake AI helpers."""
from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from core import config, llm_gateway
from core.schemas import (CitizenInfo, ComplaintDraft, Department, GeoLocation, HandoffLinks,
                          LLMResponse, LocationSource, Severity, WasteReport, WasteType)

SETTING_NAMES = [
    "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "GEMINI_MODEL", "GROQ_VISION_MODEL",
    "GROQ_TEXT_MODEL", "OPENROUTER_MODEL", "LLM_TIMEOUT_SECONDS", "STORAGE_BACKEND", "SQLITE_PATH",
    "SUPABASE_URL", "SUPABASE_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "DEMO_MODE",
    "DEMO_DEPARTMENT_EMAIL", "APP_BASE_URL", "OFFICER_PIN", "SMTP_USER", "SMTP_PASSWORD",
    "SMTP_HOST", "SMTP_PORT", "ESCALATION_HOURS", "CLEANUP_MIN_CONFIDENCE",
    "MAX_REPORTS_PER_PHONE_PER_DAY", "DUPLICATE_RADIUS_M", "NEARBY_RADIUS_M",
]


@pytest.fixture(autouse=True)
def hermetic(tmp_path, monkeypatch):
    """No real secrets, a fresh SQLite file per test, caches cleared, network blocked."""
    for name in SETTING_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config, "_read_secret", lambda name: None)
    monkeypatch.setenv("STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "test.db"))

    import requests
    import smtplib

    def no_network(*a, **k):
        raise AssertionError("Network call in a test: patch it.")

    monkeypatch.setattr(requests, "get", no_network)
    monkeypatch.setattr(requests, "post", no_network)
    monkeypatch.setattr(smtplib, "SMTP", no_network)
    monkeypatch.setattr(smtplib, "SMTP_SSL", no_network)
    _reset_all()
    yield
    _reset_all()


def _reset_all() -> None:
    config.reset_settings_cache()
    llm_gateway.reset_cooldowns()
    llm_gateway.reset_usage()
    llm_gateway.set_session_keys({})
    from services import geo, routing, storage

    storage.reset_repository_cache()
    geo.reset_geo_caches()
    routing.load_departments.cache_clear()


# ------------------------------------------------------------------ helpers
def make_image(width: int = 640, height: int = 480, color=(120, 90, 60), fmt: str = "JPEG",
               exif: bytes | None = None) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color)
    kwargs = {"exif": exif} if exif else {}
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


def llm(payload: dict | str, provider: str = "gemini") -> LLMResponse:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return LLMResponse(text=text, provider=provider, model="fake-model", latency_ms=5)


def make_citizen(phone: str = "03001234567", email: str | None = None) -> CitizenInfo:
    return CitizenInfo(name="Ali Raza", phone=phone, landmark="Near Jinnah Park", email=email)


def make_location(lat: float = 31.4180, lon: float = 73.0790, district: str = "Faisalabad") -> GeoLocation:
    return GeoLocation(lat=lat, lon=lon, source=LocationSource.BROWSER, address="Jinnah Colony, Faisalabad",
                       area="Jinnah Colony", city="Faisalabad", district=district)


def make_report(sha: str = "sha-1", lat: float = 31.4180, lon: float = 73.0790,
                wtype: WasteType = WasteType.HOUSEHOLD_GARBAGE,
                severity: Severity = Severity.HIGH, with_location: bool = True) -> WasteReport:
    return WasteReport(is_waste=True, confidence=0.9, waste_types=[wtype], primary_type=wtype,
                       severity=severity, estimated_volume="about one handcart",
                       hazards=["on the road"], description="A pile of garbage beside a wall.",
                       image_sha256=sha, location=make_location(lat, lon) if with_location else None,
                       llm_provider="gemini")


def make_draft(tracking_id: str, district: str = "Faisalabad") -> ComplaintDraft:
    dept = Department(id="fwmc-faisalabad", name="Faisalabad Waste Management Company (FWMC)",
                      district=district)
    return ComplaintDraft(
        tracking_id=tracking_id, category="Heaps of Garbage", subject=f"Garbage - {tracking_id}",
        body_en=f"Respected Sir/Madam, please clean it. Tracking ID: {tracking_id}",
        body_ur="محترم جناب، براہ کرم صفائی کروائیں۔", department=dept,
        handoff=HandoffLinks(call_uri="tel:1139", whatsapp_url="https://wa.me/?text=x", copy_text="x"),
        llm_provider="gemini",
    )
