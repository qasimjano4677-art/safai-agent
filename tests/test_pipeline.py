"""Pipeline (every branch), the SMTP mailer, and multi-key LLM rotation."""
from __future__ import annotations

import pytest

from agents import complaint, reporter, tracker
from core import config, llm_gateway, pipeline
from core.exceptions import AllProvidersFailedError, RateLimitedError
from core.schemas import ComplaintStatus
from services import mailer
from tests.conftest import make_citizen, make_draft, make_image, make_report


@pytest.fixture
def stage(monkeypatch):
    """Real tracker + SQLite, fake reporter and complaint writer."""
    state = {"report": make_report(), "drafts": 0}
    monkeypatch.setattr(reporter, "analyze_photo", lambda *a, **k: state["report"].model_copy(deep=True))

    def fake_draft(report, citizen, tid):
        state["drafts"] += 1
        return make_draft(tid)

    monkeypatch.setattr(complaint, "draft_complaint", fake_draft)
    return state


def run(steps=None, **kw):
    return pipeline.run_report_pipeline(make_image(), "a.jpg", make_citizen(**kw),
                                        on_step=(steps.append if steps is not None else None))


def test_success_without_email(stage):
    steps = []
    res = run(steps)
    assert res.ok and res.complaint.status == ComplaintStatus.SUBMITTED and not res.dispatched
    assert steps == [pipeline.STEP_PHOTO, pipeline.STEP_LOCATION, pipeline.STEP_DUPLICATES,
                     pipeline.STEP_WRITE, pipeline.STEP_SAVE, pipeline.STEP_SEND, pipeline.STEP_DONE]


def test_success_with_auto_email(stage, monkeypatch):
    monkeypatch.setenv("SMTP_USER", "bot@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "pw")
    monkeypatch.setenv("DEMO_DEPARTMENT_EMAIL", "team@example.com")
    config.reset_settings_cache()
    monkeypatch.setattr(mailer, "send_email", lambda *a, **k: True)
    res = run()
    assert res.ok and res.dispatched and res.dispatched_to == "team@example.com"
    assert res.complaint.status == ComplaintStatus.FORWARDED


def test_not_waste_and_low_confidence(stage):
    stage["report"] = make_report().model_copy(update={"is_waste": False, "rejection_reason": "A selfie."})
    res = run()
    assert not res.ok and res.error_code == "NOT_WASTE" and res.user_message == "A selfie."
    stage["report"] = make_report().model_copy(update={"confidence": 0.4})
    assert run().error_code == "NOT_WASTE"


def test_no_location(stage):
    stage["report"] = make_report(with_location=False)
    res = run()
    assert not res.ok and res.error_code == "NO_LOCATION" and res.report is not None


def test_rate_limited(stage, monkeypatch):
    monkeypatch.setattr(tracker, "check_rate_limit", lambda phone: (_ for _ in ()).throw(RateLimitedError()))
    assert run().error_code == "RATE_LIMITED"


def test_duplicate_merges_without_llm(stage):
    first = run()
    stage["drafts"] = 0
    second = run(phone="03007777777")
    assert second.ok and second.merged_into_existing and stage["drafts"] == 0
    assert second.complaint.tracking_id == first.complaint.tracking_id and second.complaint.upvotes == 1


def test_llm_down_and_unexpected(stage, monkeypatch):
    monkeypatch.setattr(reporter, "analyze_photo", lambda *a, **k: (_ for _ in ()).throw(AllProvidersFailedError()))
    assert run().error_code == "LLM_UNAVAILABLE"
    monkeypatch.setattr(reporter, "analyze_photo", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert run().error_code == "UNEXPECTED"


def test_crashing_callback(stage):
    res = pipeline.run_report_pipeline(make_image(), "a.jpg", make_citizen(),
                                       on_step=lambda s: (_ for _ in ()).throw(ValueError()))
    assert res.ok


# ---------------------------------------------------------------- real SMTP code path
def test_mailer_smtp(monkeypatch):
    import smtplib

    monkeypatch.setenv("SMTP_USER", "bot@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "pw")
    config.reset_settings_cache()
    log = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            log["host"] = (host, port)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context):
            log["tls"] = True

        def login(self, user, pw):
            log["login"] = user

        def send_message(self, msg):
            log["msg"] = msg

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    assert mailer.send_email("x@y.com", "Hi", "Body", "<p>Body</p>", [("a.jpg", b"123", "image/jpeg")])
    assert log["host"] == ("smtp.gmail.com", 587) and log["tls"] and log["login"] == "bot@gmail.com"
    assert log["msg"]["To"] == "x@y.com" and len(list(log["msg"].iter_attachments())) == 1

    def refuse(*a, **k):
        raise smtplib.SMTPAuthenticationError(535, b"bad")

    monkeypatch.setattr(smtplib, "SMTP", refuse)
    assert mailer.send_email("x@y.com", "Hi", "Body") is False


def test_mailer_unconfigured():
    assert mailer.send_email("x@y.com", "Hi", "Body") is False


# ---------------------------------------------------------------- several keys per provider
class RateLimited(Exception):
    status_code = 429


def test_multiple_keys_rotate(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g1, g2")
    monkeypatch.setenv("GROQ_API_KEY", "q1")
    config.reset_settings_cache()
    used = []

    def fake_gemini(**kw):
        used.append(kw["api_key"])
        if kw["api_key"] == "g1":
            raise RateLimited()
        return "OK"

    monkeypatch.setattr(llm_gateway, "_call_gemini", fake_gemini)
    monkeypatch.setattr(llm_gateway, "_call_openai_compat", lambda **kw: "groq")
    assert llm_gateway.generate_text("hi").provider == "gemini" and used == ["g1", "g2"]
    used.clear()
    llm_gateway.generate_text("hi")
    assert used == ["g2"]  # g1 is cooling down
    status = llm_gateway.provider_status()[0]
    assert status["keys"] == 2 and status["cooling_down"] is False


def test_all_keys_limited_falls_to_next_provider(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g1,g2")
    monkeypatch.setenv("GROQ_API_KEY", "q1")
    config.reset_settings_cache()
    monkeypatch.setattr(llm_gateway, "_call_gemini", lambda **kw: (_ for _ in ()).throw(RateLimited()))
    monkeypatch.setattr(llm_gateway, "_call_openai_compat", lambda **kw: "from groq")
    assert llm_gateway.generate_text("hi").provider == "groq"
    assert llm_gateway.provider_status()[0]["cooling_down"] is True
