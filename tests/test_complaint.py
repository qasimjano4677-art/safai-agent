"""Agent 2 (Complaint writer), routing and handoff links. No network, no keys."""
from __future__ import annotations

from urllib.parse import unquote

import pytest

from agents import complaint
from core import config, llm_gateway
from core.exceptions import AllProvidersFailedError
from core.schemas import CitizenInfo, Department, Severity, WasteType
from services import geo, routing, submission
from tests.conftest import llm, make_citizen, make_report

TID = "SAF-FSD-261218-K7Q2"
GOOD = {"subject": f"Heaps of Garbage at Jinnah Colony, Faisalabad - {TID}",
        "body_en": f"Respected Sir/Madam,\nGarbage at Jinnah Colony.\nRegards,\nAli Raza\n03001234567\nTracking ID: {TID}",
        "body_ur": f"محترم جناب/محترمہ، جناح کالونی میں کوڑے کا ڈھیر موجود ہے۔ براہ کرم صفائی کروائیں۔ {TID}"}


def _ai(monkeypatch, payload=None, exc=None):
    def fake(prompt, system=None, **kw):
        if exc:
            raise exc
        return llm(payload, provider="groq")

    monkeypatch.setattr(llm_gateway, "generate_text", fake)


def test_llm_success(monkeypatch):
    _ai(monkeypatch, GOOD)
    d = complaint.draft_complaint(make_report(), make_citizen(), TID)
    assert d.llm_provider == "groq" and TID in d.body_en and TID in d.handoff.copy_text
    assert d.department.id == "fwmc-faisalabad" and d.category == "Heaps of Garbage"
    assert d.handoff.call_uri == "tel:1139"


def test_english_only_urdu_replaced(monkeypatch):
    _ai(monkeypatch, {**GOOD, "body_ur": "Mohtaram janab, kachra para hai"})
    d = complaint.draft_complaint(make_report(), make_citizen(), TID)
    assert d.llm_provider == "groq" and "محترم" in d.body_ur


@pytest.mark.parametrize("bad", ["Call 0300-7654321 for info", "Email fwmc@example.gov.pk"])
def test_invented_contact_uses_template(monkeypatch, bad):
    _ai(monkeypatch, {**GOOD, "body_en": GOOD["body_en"] + "\n" + bad})
    d = complaint.draft_complaint(make_report(), make_citizen(), TID)
    assert d.llm_provider == "template"


def test_all_providers_failed_uses_template(monkeypatch):
    _ai(monkeypatch, exc=AllProvidersFailedError("down"))
    d = complaint.draft_complaint(make_report(), make_citizen(), TID)
    assert d.llm_provider == "template" and TID in d.body_en and TID in d.body_ur


def test_template_with_missing_fields(monkeypatch):
    _ai(monkeypatch, exc=AllProvidersFailedError("down"))
    r = make_report(severity=Severity.CRITICAL)
    r.hazards = []
    r.location.area = None
    r.location.address = None
    c = CitizenInfo(name="Sara", phone="03111234567")
    d = complaint.draft_complaint(r, c, TID)
    for body in (d.body_en, d.body_ur):
        assert "None" not in body and "- \n" not in body and ": \n" not in body
    assert "within a few hours" in d.body_en and "فوری" in d.body_ur


def test_find_department():
    assert routing.find_department("lahore").id == "lwmc-lahore"
    assert routing.find_department("Atlantis").id == routing.DEFAULT_ID
    assert routing.find_department(None).helpline == "1139"


def test_every_waste_type_has_category():
    for wt in WasteType:
        assert routing.category_for(wt) and routing.category_for(wt) in complaint.CATEGORY_UR


def test_departments_file_valid():
    deps = routing.load_departments()
    ids = [d.id for d in deps]
    assert len(ids) == len(set(ids))
    assert sum(d.district == "Punjab" for d in deps) == 1
    for d in deps:
        assert d.district == "Punjab" or d.district in geo.PUNJAB_DISTRICTS
        assert not (d.email and not d.verified), f"{d.id}: email set but not verified"


def test_handoff_links(monkeypatch):
    dept = Department(id="x", name="X", district="Lahore", whatsapp="923001112222", verified=True)
    h = submission.build_handoff("Subj", "Body", "اردو متن", dept, TID)
    assert h.whatsapp_url.startswith("https://wa.me/923001112222?text=")
    assert "اردو متن" in unquote(h.whatsapp_url) and h.mailto_url is None  # no demo email set
    unverified = dept.model_copy(update={"verified": False})
    assert submission.build_handoff("S", "B", "U", unverified, TID).whatsapp_url.startswith("https://wa.me/?text=")

    monkeypatch.setenv("DEMO_DEPARTMENT_EMAIL", "team@example.com")
    config.reset_settings_cache()
    long = submission.build_handoff("Subj", "word " * 2000, "U", dept, TID)
    assert long.mailto_url.startswith("mailto:team@example.com") and len(long.mailto_url) <= 1800
    assert TID in unquote(long.mailto_url)


def test_live_mode_uses_only_verified_email(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("DEMO_DEPARTMENT_EMAIL", "team@example.com")
    config.reset_settings_cache()
    unverified = Department(id="x", name="X", district="Lahore", email="a@b.pk", verified=False)
    assert submission.recipient_for(unverified) is None
    assert submission.recipient_for(unverified.model_copy(update={"verified": True})) == "a@b.pk"


def test_subject_truncated(monkeypatch):
    _ai(monkeypatch, {**GOOD, "subject": "S" * 300})
    d = complaint.draft_complaint(make_report(), make_citizen(), TID)
    assert len(d.subject) <= 100
