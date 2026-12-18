"""Agent 2 — Complaint Writer.

Turns a WasteReport into a formal English + Urdu complaint, routes it to the right
department and builds the manual handoff links. It never fails the citizen: if every
LLM is down or gives a bad answer, a template produces the complaint.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from core import llm_gateway
from core.config import get_settings
from core.exceptions import AllProvidersFailedError, LLMResponseFormatError
from core.schemas import CitizenInfo, ComplaintDraft, Severity, WasteReport
from core.utils import now_utc, to_pk_time
from services.routing import category_for, find_department
from services.submission import build_handoff

logger = logging.getLogger(__name__)

MAX_SUBJECT = 100
MAX_BODY = 1200
_URDU_RE = re.compile(r"[\u0600-\u06FF]")
_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?92|0)?\s*3\d{2}[\s-]?\d{7}")

CATEGORY_UR = {
    "Heaps of Garbage": "کوڑے کے ڈھیر",
    "Overflowing Container / Bin": "بھرا ہوا کوڑا دان",
    "Construction Debris (Malba)": "تعمیراتی ملبہ",
    "Choked Drain / Nullah": "بند نالی / نالہ",
    "Waste in Open Plot": "خالی پلاٹ میں کوڑا",
    "Burning of Waste": "کوڑا جلانا",
    "Dead Animal": "مردہ جانور",
    "Medical / Hazardous Waste": "طبی / خطرناک فضلہ",
    "Littering": "بکھرا ہوا کچرا",
    "Other Sanitation Issue": "صفائی کا دیگر مسئلہ",
}
SEVERITY_EN = {Severity.LOW: "Low", Severity.MEDIUM: "Medium", Severity.HIGH: "High", Severity.CRITICAL: "Critical"}
SEVERITY_UR = {Severity.LOW: "کم", Severity.MEDIUM: "درمیانی", Severity.HIGH: "زیادہ", Severity.CRITICAL: "انتہائی سنگین"}
URGENCY_EN = {Severity.CRITICAL: "immediately, within a few hours", Severity.HIGH: "within 24 hours"}
URGENCY_UR = {Severity.CRITICAL: "فوری طور پر، چند گھنٹوں کے اندر", Severity.HIGH: "24 گھنٹوں کے اندر"}
VOLUME_UR = {
    "a few items": "چند اشیاء", "about one bag": "تقریباً ایک تھیلا",
    "about one handcart": "تقریباً ایک ہتھ ریڑھی", "about one loader rickshaw": "تقریباً ایک لوڈر رکشہ",
    "about one small truck": "تقریباً ایک چھوٹا ٹرک", "more than one truck": "ایک ٹرک سے زیادہ",
}

SYSTEM_PROMPT = """You write formal complaints from a citizen to a municipal sanitation department in Punjab, Pakistan.

Use ONLY the facts in the JSON you receive. Never invent names, officials, dates, addresses, phone numbers,
email addresses, history (e.g. "for the past month") or health claims that are not in the facts.

body_en (120-220 words):
1. "Respected Sir/Madam,"
2. One sentence stating the problem and its location.
3. A short bullet list: type, severity, estimated volume, hazards (if any), landmark (if any), address,
   map link, tracking link.
4. One sentence requesting removal with urgency matching severity:
   critical -> "immediate action, within hours"; high -> "action within 24 hours"; otherwise "at the earliest".
5. Close with "Regards," then the citizen's name, phone number and the tracking ID.

body_ur: the same content in natural, formal Urdu written in Urdu script (not Roman Urdu, not Hindi),
suitable for a government office. Keep the map link, tracking link, tracking ID and phone number in Latin
characters and digits.

subject: "[Category] at [area or landmark], [city] - [Tracking ID]" (under 100 characters).

Return JSON only: {"subject": string, "body_en": string, "body_ur": string}
"""

USER_PROMPT_TEMPLATE = "Write the complaint using these facts:\n{facts_json}"


def _place(report: WasteReport, citizen: CitizenInfo) -> str:
    loc = report.location
    parts = [p for p in ((loc.area if loc else None), citizen.landmark, (loc.city if loc else None)) if p]
    return ", ".join(dict.fromkeys(parts)) or "the reported location"


def _build_facts(report: WasteReport, citizen: CitizenInfo, tracking_id: str,
                 department_name: str, category: str) -> dict[str, Any]:
    """Only verified facts. Optional fields are left out instead of set to None."""
    loc = report.location
    settings = get_settings()
    facts: dict[str, Any] = {
        "tracking_id": tracking_id,
        "reported_at": to_pk_time(now_utc()).strftime("%d %b %Y, %I:%M %p"),
        "department": department_name,
        "category": category,
        "severity": report.severity.value,
        "estimated_volume": report.estimated_volume,
        "what_the_photo_shows": report.description,
        "citizen_name": citizen.name,
        "citizen_phone": citizen.phone,
        "place": _place(report, citizen),
        "tracking_link": f"{settings.app_base_url.rstrip('/')}/Track_Complaint?id={tracking_id}",
    }
    if report.hazards:
        facts["hazards"] = report.hazards
    if citizen.landmark:
        facts["landmark"] = citizen.landmark
    if loc:
        facts["coordinates"] = f"{loc.lat:.5f}, {loc.lon:.5f}"
        facts["map_link"] = f"https://www.google.com/maps?q={loc.lat:.5f},{loc.lon:.5f}"
        for key in ("address", "area", "city", "district"):
            value = getattr(loc, key)
            if value:
                facts[key] = value
    return facts


def _template_draft(facts: dict[str, Any], severity: Severity) -> tuple[str, str, str]:
    """Deterministic English + Urdu complaint that reads well with any missing optional field."""
    tid, cat = facts["tracking_id"], facts["category"]
    subject = f"{cat} at {facts['place']} - {tid}"

    en = [f"Respected Sir/Madam,", "",
          f"I would like to report a sanitation problem ({cat.lower()}) at {facts['place']}.", "",
          f"- Type: {cat}", f"- Severity: {SEVERITY_EN[severity]}",
          f"- Estimated volume: {facts['estimated_volume']}"]
    if facts.get("hazards"):
        en.append(f"- Hazards: {', '.join(facts['hazards'])}")
    if facts.get("landmark"):
        en.append(f"- Landmark: {facts['landmark']}")
    if facts.get("address"):
        en.append(f"- Address: {facts['address']}")
    if facts.get("map_link"):
        en.append(f"- Map: {facts['map_link']}")
    en.append(f"- Reported: {facts['reported_at']}")
    en.append(f"- Track status: {facts['tracking_link']}")
    en += ["", f"Kindly arrange its removal {URGENCY_EN.get(severity, 'at the earliest')}.", "",
           "Regards,", facts["citizen_name"], f"Phone: {facts['citizen_phone']}", f"Tracking ID: {tid}"]

    cat_ur = CATEGORY_UR.get(cat, CATEGORY_UR["Other Sanitation Issue"])
    ur = ["محترم جناب/محترمہ،", "",
          f"{facts['place']} پر {cat_ur} کا مسئلہ موجود ہے، جس کی تصویر Safai Agent کے ذریعے رپورٹ کی گئی ہے۔", "",
          f"- نوعیت: {cat_ur}", f"- شدت: {SEVERITY_UR[severity]}",
          f"- اندازاً مقدار: {VOLUME_UR.get(facts['estimated_volume'], facts['estimated_volume'])}"]
    if facts.get("hazards"):
        ur.append(f"- خطرات: {', '.join(facts['hazards'])}")
    if facts.get("landmark"):
        ur.append(f"- قریبی نشان: {facts['landmark']}")
    if facts.get("address"):
        ur.append(f"- پتہ: {facts['address']}")
    if facts.get("map_link"):
        ur.append(f"- نقشہ: {facts['map_link']}")
    ur.append(f"- تاریخ و وقت: {facts['reported_at']}")
    ur.append(f"- صورتحال دیکھیں: {facts['tracking_link']}")
    if severity in URGENCY_UR:
        request = f"براہ کرم {URGENCY_UR[severity]} اس جگہ کی صفائی کروائیں۔"
    else:
        request = "براہ کرم جلد از جلد اس جگہ کی صفائی کروائیں۔"
    ur += ["", request, "", "شکریہ،", facts["citizen_name"],
           f"فون: {facts['citizen_phone']}", f"ٹریکنگ نمبر: {tid}"]
    return subject[:MAX_SUBJECT], "\n".join(en), "\n".join(ur)


def _digits(text: str) -> str:
    d = re.sub(r"\D", "", text)
    return "0" + d[2:] if d.startswith("92") else d


def _invented_contact(text: str, citizen_phone: str) -> bool:
    """True if the text contains an email address or a phone number other than the citizen's."""
    if _EMAIL_RE.search(text):
        return True
    return any(_digits(m) != citizen_phone for m in _PHONE_RE.findall(text))


def _validate_draft_text(data: dict, facts: dict[str, Any]) -> tuple[str, str, str] | None:
    """Return a cleaned (subject, body_en, body_ur), or None if the LLM answer is unusable."""
    subject = str(data.get("subject") or "").strip()
    body_en = str(data.get("body_en") or "").strip()
    body_ur = str(data.get("body_ur") or "").strip()
    if not (subject and body_en and body_ur):
        return None
    tid, phone = facts["tracking_id"], facts["citizen_phone"]
    if _invented_contact(body_en, phone) or _invented_contact(body_ur, phone):
        logger.warning("LLM draft contained contact details not in the facts; using template.")
        return None
    if len(subject) > MAX_SUBJECT:
        subject = subject[: MAX_SUBJECT - 1].rsplit(" ", 1)[0] + "…"
    body_en = body_en[:MAX_BODY]
    if tid not in body_en:
        body_en = body_en[: MAX_BODY - 40].rstrip() + f"\n\nTracking ID: {tid}"
    if len(_URDU_RE.findall(body_ur)) < 10:
        return subject, body_en, ""  # caller fills in the template Urdu
    return subject, body_en, body_ur[:MAX_BODY]


def draft_complaint(report: WasteReport, citizen: CitizenInfo, tracking_id: str) -> ComplaintDraft:
    """Write the complaint in English and Urdu and route it.

    Never raises for LLM problems: falls back to the template (llm_provider="template").
    """
    department = find_department(report.location.district if report.location else None)
    category = category_for(report.primary_type)
    facts = _build_facts(report, citizen, tracking_id, department.name, category)
    t_subject, t_en, t_ur = _template_draft(facts, report.severity)

    subject, body_en, body_ur, provider = t_subject, t_en, t_ur, "template"
    try:
        resp = llm_gateway.generate_text(
            USER_PROMPT_TEMPLATE.format(facts_json=json.dumps(facts, ensure_ascii=False, indent=1)),
            SYSTEM_PROMPT, json_mode=True, temperature=0.3, max_tokens=1600,
        )
        cleaned = _validate_draft_text(llm_gateway.parse_json(resp.text), facts)
        if cleaned:
            subject, body_en, body_ur = cleaned
            body_ur = body_ur or t_ur
            provider = resp.provider
    except (AllProvidersFailedError, LLMResponseFormatError) as exc:
        logger.warning("Complaint LLM unavailable (%s); using template.", exc.code)
    except Exception:  # noqa: BLE001 - the citizen must always get a complaint
        logger.exception("Unexpected error drafting complaint; using template.")

    handoff = build_handoff(subject, body_en, body_ur, department, tracking_id)
    return ComplaintDraft(tracking_id=tracking_id, category=category, subject=subject,
                          body_en=body_en, body_ur=body_ur, department=department,
                          handoff=handoff, llm_provider=provider)
