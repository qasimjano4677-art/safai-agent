"""Automatic email delivery (v1.1): complaints, overdue reminders, daily digests, citizen updates.

Uses plain SMTP, so any free mailbox works. Recommended: a dedicated Gmail account with
2-Step Verification on and an "App password" (Google Account -> Security -> App passwords).
SMTP_HOST=smtp.gmail.com, SMTP_PORT=587, SMTP_USER=<the gmail>, SMTP_PASSWORD=<app password>.
Free Gmail sends roughly a few hundred emails per day, plenty for a hackathon.

Every public function returns True/False and never raises.
"""
from __future__ import annotations

import base64
import html
import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Iterable, Optional

from core.config import get_settings
from core.schemas import Complaint
from core.utils import to_pk_time

log = logging.getLogger(__name__)

SMTP_TIMEOUT_S = 20


def is_configured() -> bool:
    """True when SMTP user and password are set."""
    s = get_settings()
    return bool(s.smtp_user and s.smtp_password)


def send_email(to: str, subject: str, text: str, html_body: Optional[str] = None,
               attachments: Iterable[tuple[str, bytes, str]] = ()) -> bool:
    """Send one email. attachments = [(filename, bytes, "image/jpeg"), ...]. Never raises."""
    s = get_settings()
    if not is_configured() or not to:
        log.info("Email skipped (SMTP not configured or no recipient).")
        return False
    msg = EmailMessage()
    msg["From"] = formataddr((s.mail_from_name, s.smtp_user or ""))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain="safai-agent.local")
    msg.set_content(text)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    for filename, data, mime in attachments:
        maintype, _, subtype = mime.partition("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype or "octet-stream", filename=filename)
    try:
        context = ssl.create_default_context()
        if s.smtp_port == 465:
            with smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=SMTP_TIMEOUT_S, context=context) as server:
                server.login(s.smtp_user, s.smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=SMTP_TIMEOUT_S) as server:
                server.starttls(context=context)
                server.login(s.smtp_user, s.smtp_password)
                server.send_message(msg)
        log.info("Email sent: %s", subject[:80])
        return True
    except (smtplib.SMTPException, OSError) as exc:
        log.warning("Email failed (%s): %s", type(exc).__name__, str(exc)[:120])
        return False


def _track_url(c: Complaint) -> str:
    return f"{get_settings().app_base_url.rstrip('/')}/Track_Complaint?id={c.tracking_id}"


def _photo(c: Complaint) -> list[tuple[str, bytes, str]]:
    if not c.thumbnail_b64:
        return []
    try:
        return [(f"{c.tracking_id}.jpg", base64.b64decode(c.thumbnail_b64), "image/jpeg")]
    except ValueError:
        return []


def email_complaint(c: Complaint, to: str, reminder: bool = False) -> bool:
    """Send the complaint (or an overdue reminder) to the department, photo attached."""
    hours = get_settings().escalation_hours
    prefix = f"REMINDER (open > {hours}h): " if reminder else ""
    intro = (f"This complaint is still open {hours} hours after it was reported. "
             "Please treat it as a priority.\n\n" if reminder else "")
    footer = (f"\n\n---\nTrack this complaint: {_track_url(c)}\n"
              "Sent automatically by Safai Agent, an independent citizen reporting tool "
              "(not affiliated with the Government of Punjab).")
    text = f"{intro}{c.draft.body_en}\n\n{c.draft.body_ur}{footer}"
    page = (f'<p style="color:#b00"><b>{html.escape(intro.strip())}</b></p>' if reminder else "") + \
        f'<pre style="font-family:sans-serif;white-space:pre-wrap">{html.escape(c.draft.body_en)}</pre>' \
        f'<div dir="rtl" style="font-size:16px;line-height:1.9;white-space:pre-wrap">{html.escape(c.draft.body_ur)}</div>' \
        f'<p><a href="{html.escape(_track_url(c), quote=True)}">Track this complaint</a></p>' \
        '<p style="color:#888;font-size:12px">Sent automatically by Safai Agent, an independent citizen ' \
        'reporting tool (not affiliated with the Government of Punjab).</p>'
    return send_email(to, prefix + c.draft.subject, text, page, _photo(c))


def email_digest(to: str, department_name: str, complaints: list[Complaint]) -> bool:
    """One prioritised summary of open complaints for a department."""
    if not complaints:
        return False
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    items = sorted(complaints, key=lambda c: (order.get(c.report.severity.value, 4), c.created_at))
    lines, rows = [], []
    for i, c in enumerate(items, 1):
        loc = c.report.location
        where = ", ".join(p for p in ((loc.area if loc else None), (loc.city if loc else None)) if p) or "Unknown"
        when = to_pk_time(c.created_at).strftime("%d %b, %I:%M %p")
        maps = f"https://www.google.com/maps?q={loc.lat:.5f},{loc.lon:.5f}" if loc else ""
        lines.append(f"{i}. [{c.report.severity.value.upper()}] {c.draft.category} at {where} "
                     f"(reported {when}, {c.upvotes} confirmations) {c.tracking_id} {maps}")
        rows.append(f"<tr><td>{i}</td><td><b>{html.escape(c.report.severity.value.upper())}</b></td>"
                    f"<td>{html.escape(c.draft.category)}</td><td>{html.escape(where)}</td>"
                    f"<td>{html.escape(when)}</td><td>{c.upvotes}</td>"
                    f'<td><a href="{html.escape(maps, quote=True)}">map</a> · '
                    f'<a href="{html.escape(_track_url(c), quote=True)}">{html.escape(c.tracking_id)}</a></td></tr>')
    critical = sum(1 for c in items if c.report.severity.value in ("critical", "high"))
    subject = f"Daily waste report: {len(items)} open spots ({critical} high/critical) - {department_name}"
    text = f"Open complaints for {department_name}, most urgent first:\n\n" + "\n".join(lines)
    page = (f"<h3>Open complaints for {html.escape(department_name)}</h3>"
            '<table border="1" cellpadding="6" style="border-collapse:collapse;font-family:sans-serif;font-size:13px">'
            "<tr><th>#</th><th>Severity</th><th>Type</th><th>Where</th><th>Reported</th><th>👍</th><th>Links</th></tr>"
            + "".join(rows) + "</table>"
            '<p style="color:#888;font-size:12px">Sent automatically by Safai Agent.</p>')
    return send_email(to, subject, text, page)


def email_citizen_update(c: Complaint) -> bool:
    """Tell the reporter their complaint changed status (only if they gave an email)."""
    if not c.citizen.email:
        return False
    status = c.status.value.replace("_", " ").title()
    note = c.status_history[-1].note if c.status_history and c.status_history[-1].note else ""
    text = (f"Hello {c.citizen.name},\n\nYour complaint {c.tracking_id} ({c.draft.category}) is now: {status}.\n"
            f"{note}\n\nTrack it: {_track_url(c)}\n\nThank you for helping keep your area clean.\nSafai Agent")
    attachments = []
    if c.after_thumbnail_b64:
        try:
            attachments = [("after.jpg", base64.b64decode(c.after_thumbnail_b64), "image/jpeg")]
        except ValueError:
            attachments = []
    return send_email(c.citizen.email, f"Your complaint {c.tracking_id} is now {status}", text,
                      attachments=attachments)
