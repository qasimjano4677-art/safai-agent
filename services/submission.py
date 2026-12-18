"""One-tap handoff links (call 1139, WhatsApp, email draft, copy text).

These are the citizen's manual backup. The main route in v1.1 is the automatic
email sent by services/mailer.py through agents/tracker.dispatch_complaint().
"""
from __future__ import annotations

from typing import Optional
from urllib.parse import quote

from core.config import get_settings
from core.schemas import Department, HandoffLinks

MAX_MAILTO_LEN = 1800


def recipient_for(department: Department) -> Optional[str]:
    """Where complaint emails go: the demo inbox in demo mode, else a verified department email."""
    settings = get_settings()
    if settings.demo_mode:
        return settings.demo_department_email
    return department.email if department.verified and department.email else None


def _mailto(recipient: str, subject: str, body: str, tracking_id: str) -> str:
    url = f"mailto:{recipient}?subject={quote(subject, safe='')}&body={quote(body, safe='')}"
    if len(url) <= MAX_MAILTO_LEN:
        return url
    tail = f"\n\nFull details: Safai Agent tracking ID {tracking_id}"
    room = len(body)
    while room > 0:
        room -= 100
        short = body[: max(0, room)].rstrip() + "…" + tail
        url = f"mailto:{recipient}?subject={quote(subject, safe='')}&body={quote(short, safe='')}"
        if len(url) <= MAX_MAILTO_LEN:
            return url
    return f"mailto:{recipient}?subject={quote(subject, safe='')}&body={quote(tail.strip(), safe='')}"


def build_handoff(draft_subject: str, body_en: str, body_ur: str,
                  department: Department, tracking_id: str) -> HandoffLinks:
    """Build the citizen's manual handoff links. Never raises."""
    copy_text = f"{draft_subject}\n\n{body_en}\n\n{body_ur}"
    if tracking_id not in copy_text:
        copy_text += f"\n\nTracking ID: {tracking_id}"
    encoded = quote(copy_text, safe="")
    if department.whatsapp and department.verified:
        whatsapp_url = f"https://wa.me/{department.whatsapp}?text={encoded}"
    else:
        whatsapp_url = f"https://wa.me/?text={encoded}"
    recipient = recipient_for(department)
    mailto_url = _mailto(recipient, draft_subject, body_en, tracking_id) if recipient else None
    return HandoffLinks(call_uri=f"tel:{department.helpline}", whatsapp_url=whatsapp_url,
                        mailto_url=mailto_url, copy_text=copy_text)
