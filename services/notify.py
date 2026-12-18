"""Optional Telegram alerts to a public neighbourhood channel (M5, from the PDF hand-in).

Setup: create a bot with @BotFather, create a public Telegram channel, add the bot as an
administrator, then set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID (e.g. "@yourchannel").
Messages never contain the reporter's name or phone. Every function returns False
instead of raising.
"""
from __future__ import annotations

import html
import logging

import requests

from core.config import get_settings
from core.schemas import Complaint

log = logging.getLogger(__name__)

API = "https://api.telegram.org/bot{token}/sendMessage"


def send_message(message: str) -> bool:
    """Send one HTML message to the configured channel. Never raises."""
    settings = get_settings()
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        log.debug("Telegram not configured; alert skipped")
        return False
    try:
        response = requests.post(
            API.format(token=settings.telegram_bot_token),
            json={"chat_id": settings.telegram_chat_id, "text": message,
                  "parse_mode": "HTML", "disable_web_page_preview": True},
            timeout=10,
        )
        if response.status_code == 200 and response.json().get("ok") is True:
            return True
        log.warning("Telegram alert returned HTTP %s", response.status_code)
    except Exception as exc:  # noqa: BLE001
        log.warning("Telegram alert failed: %s", type(exc).__name__)
    return False


def _where(c: Complaint) -> str:
    loc = c.report.location
    area = loc.area if loc and loc.area else "Unknown area"
    city = loc.city if loc and loc.city else "Punjab"
    return html.escape(f"{area}, {city}")


def _link(c: Complaint) -> str:
    base = get_settings().app_base_url.rstrip("/")
    return html.escape(f"{base}/Track_Complaint?id={c.tracking_id}", quote=True)


def notify_new_complaint(complaint: Complaint) -> bool:
    """Announce a new report (no personal data)."""
    return send_message(
        f"🗑️ New waste report in {_where(complaint)}\n"
        f"{html.escape(complaint.draft.category)} • severity {html.escape(complaint.report.severity.value)}\n"
        f"Tracking ID: {html.escape(complaint.tracking_id)}\nSee it: {_link(complaint)}"
    )


def notify_status_change(complaint: Complaint) -> bool:
    """Announce a status change (no personal data)."""
    status = complaint.status.value.replace("_", " ").title()
    return send_message(f"Update for {html.escape(complaint.tracking_id)} in {_where(complaint)}: "
                        f"now <b>{html.escape(status)}</b>\n{_link(complaint)}")


def notify_overdue(complaint: Complaint, hours: int) -> bool:
    """Announce that a complaint is still open after the escalation deadline."""
    return send_message(f"⚠️ Still not cleaned after {hours} hours: {html.escape(complaint.draft.category)} "
                        f"in {_where(complaint)} ({html.escape(complaint.tracking_id)})\n{_link(complaint)}")
