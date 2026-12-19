"""Officer Panel (demo): plays the department's side, and runs the follow-up jobs on demand."""
from __future__ import annotations

import hmac

import pandas as pd
import streamlit as st

import ui_helpers as ui
from agents import tracker
from core.config import get_settings
from core.exceptions import SafaiError
from core.schemas import ALLOWED_TRANSITIONS, OPEN_STATUSES, ComplaintStatus
from core.utils import mask_phone
from services import mailer

ui.setup_page("Officer panel")
from ui_theme import page_header

page_header("🧑‍💼 Officer", "Update status, send reminders and digests.", "panel")
st.info("Demo panel: in real life the department works from the emails Safai Agent sends.")

settings = get_settings()
if not st.session_state.get("safai_officer_ok"):
    pin = st.text_input("Officer PIN", type="password")
    if st.button("Enter"):
        if hmac.compare_digest(pin.encode(), settings.officer_pin.encode()):
            st.session_state["safai_officer_ok"] = True
            st.rerun()
        st.error("Wrong PIN.")
    st.stop()

# ---------------------------------------------------------------- automation jobs
with st.expander("⚙️ Automation (runs daily by itself; buttons here are for the demo)", expanded=False):
    st.caption(f"Email: {'✅ configured' if mailer.is_configured() else '❌ not configured (set SMTP_USER / SMTP_PASSWORD)'}"
               f" · Mode: {'demo (all emails go to ' + (settings.demo_department_email or 'NOT SET') + ')' if settings.demo_mode else 'live'}"
               f" · Escalation after {settings.escalation_hours} h")
    c1, c2 = st.columns(2)
    if c1.button("Send overdue reminders now", width="stretch"):
        ids = tracker.escalate_overdue()
        st.success(f"Escalated {len(ids)}: {', '.join(ids)}" if ids else "Nothing overdue.")
    if c2.button("Send daily digest now", width="stretch"):
        sent = tracker.send_daily_digest()
        st.success("; ".join(f"{k}: {v}" for k, v in sent.items()) if sent else "No digest sent (no open complaints or email not configured).")

# ---------------------------------------------------------------- table
order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
allc = sorted(tracker.list_all(limit=2000), key=lambda c: (order[c.report.severity.value], c.created_at))
statuses = st.multiselect("Status", list(ComplaintStatus), default=list(OPEN_STATUSES),
                          format_func=lambda s: tracker.STATUS_LABELS[s])
rows = [c for c in allc if c.status in statuses]
st.dataframe(pd.DataFrame([{
    "Tracking ID": c.tracking_id, "Reported": ui.pk_time(c.created_at),
    "District": c.report.location.district if c.report.location else "",
    "Area": (c.report.location.area or "") if c.report.location else "",
    "Type": c.draft.category, "Severity": c.report.severity.value,
    "Status": tracker.STATUS_LABELS[c.status] + (" ⚠️" if tracker.is_overdue(c) else ""),
    "👍": c.upvotes, "Emails": c.dispatch_count, "Reporter": mask_phone(c.citizen.phone),
} for c in rows]) if rows else pd.DataFrame(), hide_index=True, width="stretch")

if not rows:
    st.stop()
pick = st.selectbox("Select a complaint", [c.tracking_id for c in rows])
c = tracker.get_complaint(pick)
with st.container(border=True):
    st.markdown(ui.status_badge(c), unsafe_allow_html=True)
    ui.show_thumb(c.thumbnail_b64)
    ui.findings(c)
    options = sorted(ALLOWED_TRANSITIONS[c.status], key=lambda s: list(ComplaintStatus).index(s))
    if options:
        new = st.selectbox("Change status to", options, format_func=lambda s: tracker.STATUS_LABELS[s])
        note = st.text_area("Note (shown on the tracking page)", placeholder="e.g. Team dispatched")
        if st.button("Update status", type="primary"):
            try:
                tracker.update_status(c.tracking_id, new, note=note.strip() or None, by="officer")
                st.success("Updated.")
                st.rerun()
            except SafaiError as exc:
                st.error(exc.user_message)
    if c.status in OPEN_STATUSES and st.button("📨 Re-send email to department"):
        ok, to = tracker.dispatch_complaint(c.tracking_id)
        st.success(f"Sent to {to}.") if ok else st.error("Email not sent (check SMTP settings and the demo inbox).")
    ui.timeline(c)

ui.footer()
