"""Agent 3 (Tracker), storage, alerts, map and the v1.1 email loop. No network."""
from __future__ import annotations

import re
from datetime import timedelta

import pytest

from agents import tracker
from core import config
from core.exceptions import (ComplaintNotFoundError, InvalidStatusTransitionError,
                             LocationNotFoundError, RateLimitedError, StorageError)
from core.schemas import CleanupCheck, ComplaintStatus as S, WasteType
from core.utils import now_utc
from services import mailer, notify
from services.storage import SupabaseRepository, get_repository
from tests.conftest import make_citizen, make_draft, make_image, make_report

ID_RE = r"^SAF-[A-Z]{3}-\d{6}-[A-HJ-NP-Z2-9]{4}$"


def create(phone="03001234567", sha="sha-1", lat=31.4180, lon=73.0790,
           wtype=WasteType.HOUSEHOLD_GARBAGE, email=None, image=True):
    tid = tracker.new_tracking_id("Faisalabad")
    return tracker.create_complaint(tid, make_citizen(phone, email), make_report(sha, lat, lon, wtype),
                                    make_draft(tid), make_image() if image else None)


def _age(c, hours):
    """Pretend a complaint was created `hours` ago."""
    c.created_at = now_utc() - timedelta(hours=hours)
    get_repository().save(c)
    return c


@pytest.fixture
def outbox(monkeypatch):
    """Configure SMTP + demo inbox and capture emails instead of sending them."""
    monkeypatch.setenv("SMTP_USER", "safai.bot@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-password")
    monkeypatch.setenv("DEMO_DEPARTMENT_EMAIL", "team@example.com")
    config.reset_settings_cache()
    sent = []
    monkeypatch.setattr(mailer, "send_email",
                        lambda to, subject, text, html_body=None, attachments=(): sent.append(
                            {"to": to, "subject": subject, "text": text, "files": list(attachments)}) or True)
    return sent


def test_tracking_id_format():
    assert re.match(ID_RE, tracker.new_tracking_id("Faisalabad")) and "-FSD-" in tracker.new_tracking_id("Faisalabad")
    assert tracker.new_tracking_id("Atlantis").startswith("SAF-PUN-")


def test_tracking_id_collisions(monkeypatch):
    monkeypatch.setattr(get_repository(), "exists", lambda tid: True)
    with pytest.raises(StorageError):
        tracker.new_tracking_id("Lahore")


def test_create_get_roundtrip():
    c = create()
    got = tracker.get_complaint("  " + c.tracking_id.lower() + " ")
    assert got == c and got.thumbnail_b64 and len(got.status_history) == 1
    assert got.status_history[0].status == S.SUBMITTED


def test_create_without_location():
    r = make_report(with_location=False)
    with pytest.raises(LocationNotFoundError):
        tracker.create_complaint("SAF-PUN-000000-AAAA", make_citizen(), r, make_draft("x"), None)


def test_unknown_id():
    with pytest.raises(ComplaintNotFoundError):
        tracker.get_complaint("SAF-PUN-000000-ZZZZ")


def test_rate_limit():
    for i in range(5):
        tracker.check_rate_limit("03001234567")
        create(sha=f"h{i}")
    with pytest.raises(RateLimitedError):
        tracker.check_rate_limit("03001234567")


def test_rate_limit_ignores_old():
    for i in range(5):
        _age(create(sha=f"h{i}"), 30)
    tracker.check_rate_limit("03001234567")  # no error


def test_duplicates():
    c = create(sha="same")
    assert tracker.find_duplicate("same", None, None, WasteType.OTHER).tracking_id == c.tracking_id
    assert tracker.find_duplicate("new", 31.41818, 73.0790, WasteType.PLASTIC_LITTER).tracking_id == c.tracking_id
    assert tracker.find_duplicate("new", 31.4198, 73.0790, WasteType.HOUSEHOLD_GARBAGE) is None  # ~200 m
    assert tracker.find_duplicate("new", 31.41818, 73.0790, WasteType.DEAD_ANIMAL) is None


def test_duplicate_skips_resolved_and_old():
    c = create(sha="a")
    tracker.update_status(c.tracking_id, S.RESOLVED)
    assert tracker.find_duplicate("b", 31.4180, 73.0790, WasteType.HOUSEHOLD_GARBAGE) is None
    _age(create(sha="c", lat=31.5, lon=73.2), 80)
    assert tracker.find_duplicate("d", 31.5, 73.2, WasteType.HOUSEHOLD_GARBAGE) is None


def test_upvote_idempotent():
    c = create()
    assert tracker.upvote(c.tracking_id, c.citizen.phone).upvotes == 0
    assert tracker.upvote(c.tracking_id, "03007654321").upvotes == 1
    assert tracker.upvote(c.tracking_id, "03007654321").upvotes == 1


def test_status_transitions():
    c = create()
    for st in (S.FORWARDED, S.IN_PROGRESS, S.RESOLVED, S.IN_PROGRESS, S.REJECTED):
        c = tracker.update_status(c.tracking_id, st)
    assert len(c.status_history) == 6
    assert tracker.update_status(c.tracking_id, S.REJECTED).status == S.REJECTED  # same status: no-op
    with pytest.raises(InvalidStatusTransitionError):
        tracker.update_status(c.tracking_id, S.IN_PROGRESS)


def test_nearby_stats_privacy():
    near = create(sha="n", lat=31.4180, lon=73.0790)
    far = create(sha="f", lat=31.4250, lon=73.0790, phone="03111111111")  # ~780 m
    assert tracker.list_nearby(31.4180, 73.0790, 500) == [near]
    assert [c.tracking_id for c in tracker.list_nearby(31.4180, 73.0790, 1000)] == [near.tracking_id, far.tracking_id]
    s = tracker.stats()
    assert s["total"] == 2 and s["by_status"]["submitted"] == 2 and s["resolved_rate"] == 0.0
    view = tracker.public_view(near)
    assert not {"phone", "name", "email", "upvoter_phones", "citizen"} & set(view)
    assert "03001234567" not in str(view) and "Ali Raza" not in str(view)


def test_empty_stats():
    assert tracker.stats() == {"total": 0, "by_status": {s.value: 0 for s in S},
                               "by_district": {}, "resolved_rate": 0.0, "overdue": 0}


def test_notify(monkeypatch):
    c = create()
    assert notify.notify_new_complaint(c) is False  # no token: no HTTP call (network is blocked)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@chan")
    config.reset_settings_cache()
    msgs = []

    class Ok:
        status_code = 200

        @staticmethod
        def json():
            return {"ok": True}

    monkeypatch.setattr(notify.requests, "post", lambda url, json, timeout: msgs.append(json["text"]) or Ok())
    assert notify.notify_new_complaint(c) is True
    assert "03001234567" not in msgs[0] and "Ali Raza" not in msgs[0]
    monkeypatch.setattr(notify.requests, "post", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    assert notify.notify_status_change(c) is False


def test_map_private():
    from services.map_utils import build_map

    c = create()
    html = build_map([c]).get_root().render()
    assert c.tracking_id in html and c.citizen.phone not in html and c.citizen.name not in html


def test_supabase_mocked():
    class Q:
        def __init__(self, log, fail=False):
            self.log, self.fail = log, fail

        def __getattr__(self, name):
            def f(*a, **k):
                self.log.append(name)
                return self
            return f

        def execute(self):
            if self.fail:
                raise RuntimeError("boom")
            return type("R", (), {"data": [], "count": 0})()

    log = []
    client = type("C", (), {"table": lambda self, name: (log.append(name), Q(log))[1]})()
    repo = SupabaseRepository("u", "k", client=client)
    repo.save(create())
    assert repo.get("X") is None and "upsert" in log and "complaints" in log
    bad = type("C", (), {"table": lambda self, name: Q([], fail=True)})()
    with pytest.raises(StorageError):
        SupabaseRepository("u", "k", client=bad).get("X")


# ---------------------------------------------------------------- v1.1 end-to-end loop
def test_dispatch_emails_and_forwards(outbox):
    c = create()
    sent, to = tracker.dispatch_complaint(c.tracking_id)
    c = tracker.get_complaint(c.tracking_id)
    assert sent and to == "team@example.com" and c.status == S.FORWARDED and c.dispatch_count == 1
    assert outbox[0]["to"] == "team@example.com" and c.tracking_id in outbox[0]["subject"]
    assert outbox[0]["files"] and outbox[0]["files"][0][2] == "image/jpeg"  # photo attached


def test_dispatch_without_smtp_does_nothing():
    c = create()
    assert tracker.dispatch_complaint(c.tracking_id) == (False, None)
    assert tracker.get_complaint(c.tracking_id).status == S.SUBMITTED


def test_escalation_once(outbox):
    old = _age(create(sha="o"), 50)
    _ = create(sha="new", lat=31.5, lon=73.2)
    assert tracker.escalate_overdue() == [old.tracking_id]
    assert tracker.escalate_overdue() == []  # only one reminder
    c = tracker.get_complaint(old.tracking_id)
    assert c.escalated_at and "REMINDER" in outbox[-1]["subject"] and tracker.is_overdue(c)
    assert "Overdue" in c.status_history[-1].note and tracker.stats()["overdue"] == 1


def test_daily_digest(outbox):
    create(sha="1")
    create(sha="2", lat=31.5, lon=73.2)
    closed = create(sha="3", lat=31.6, lon=73.3)
    tracker.update_status(closed.tracking_id, S.RESOLVED)
    result = tracker.send_daily_digest()
    digest = [m for m in outbox if m["subject"].startswith("Daily waste report")]
    assert result == {"Faisalabad Waste Management Company (FWMC)": 2} and len(digest) == 1
    assert closed.tracking_id not in digest[0]["text"]


def test_resolve_with_photo(monkeypatch, outbox):
    from agents import reporter

    c = create(email="ali@example.com")
    monkeypatch.setattr(reporter, "verify_cleanup", lambda before, after: CleanupCheck(
        same_place=True, is_clean=True, confidence=0.9, reason="Heap removed.", llm_provider="gemini"))
    done, check = tracker.resolve_with_photo(c.tracking_id, make_image(color=(250, 250, 250)), "03009998887")
    assert done.status == S.RESOLVED and done.after_thumbnail_b64 and done.status_history[-1].by == "ai"
    assert "0300*****87" in done.status_history[-1].note
    assert any(m["to"] == "ali@example.com" for m in outbox)  # citizen told
    with pytest.raises(InvalidStatusTransitionError):
        tracker.resolve_with_photo(c.tracking_id, make_image(), None)


@pytest.mark.parametrize("check", [
    CleanupCheck(same_place=False, is_clean=True, confidence=0.9, reason="", llm_provider="g"),
    CleanupCheck(same_place=True, is_clean=False, confidence=0.9, reason="", llm_provider="g"),
    CleanupCheck(same_place=True, is_clean=True, confidence=0.4, reason="", llm_provider="g"),
])
def test_resolve_with_photo_rejected(monkeypatch, check):
    from agents import reporter

    c = create()
    monkeypatch.setattr(reporter, "verify_cleanup", lambda before, after: check)
    after, _ = tracker.resolve_with_photo(c.tracking_id, make_image(), None)
    assert after.status == S.SUBMITTED and after.after_thumbnail_b64 is None


def test_official_reference():
    c = create()
    assert tracker.set_official_reference(c.tracking_id, "  1139-778899 ").official_reference == "1139-778899"
    assert tracker.public_view(tracker.get_complaint(c.tracking_id))["official_reference"] == "1139-778899"
