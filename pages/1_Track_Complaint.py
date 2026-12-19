"""Track a complaint, link the government's complaint number, and close it with an "after" photo."""
from __future__ import annotations

import streamlit as st

import ui_helpers as ui
from agents import tracker
from core.exceptions import SafaiError
from core.schemas import OPEN_STATUSES, Complaint
from core.utils import normalize_pk_phone

ui.setup_page("Track")
from ui_theme import page_header

page_header("🔎 Track a", "Follow your complaint from report to cleanup.", "complaint")


def card(c: Complaint, key: str) -> None:
    st.markdown(f"### `{c.tracking_id}`")
    st.markdown(ui.status_badge(c), unsafe_allow_html=True)
    cols = st.columns(2)
    with cols[0]:
        ui.show_thumb(c.thumbnail_b64, "Reported")
    with cols[1]:
        if c.after_thumbnail_b64:
            ui.show_thumb(c.after_thumbnail_b64, "After cleanup (AI-verified)")
    ui.findings(c)
    st.markdown(f"**Department:** {c.draft.department.name} · **👍 Confirmations:** {c.upvotes}"
                + (f" · **Govt. complaint no.:** {c.official_reference}" if c.official_reference else ""))
    if c.dispatch_count:
        st.caption(f"📨 Emailed to the department {c.dispatch_count} time(s), last on {ui.pk_time(c.last_dispatched_at)}.")

    st.markdown("#### Timeline")
    ui.timeline(c)

    if c.status in OPEN_STATUSES:
        st.markdown("#### ✅ Has it been cleaned?")
        st.caption("Anyone nearby can upload a new photo of the same spot. "
                   "The AI compares it with the original and closes the complaint if it's clean.")
        after = st.file_uploader("Photo of the spot now", type=["jpg", "jpeg", "png", "webp", "heic"],
                                 key=f"after_{key}")
        if after is not None and st.button("Check cleanup", key=f"chk_{key}", type="primary", width="stretch"):
            with st.spinner("Comparing the photos…"):
                try:
                    updated, check = tracker.resolve_with_photo(c.tracking_id, after.getvalue())
                except SafaiError as exc:
                    if exc.code == "LLM_UNAVAILABLE":
                        ui.ai_unavailable_help(f"track_{key}")
                    else:
                        st.error(exc.user_message)
                else:
                    if updated.status.value == "resolved":
                        st.success(f"🎉 Verified clean! {check.reason}")
                        st.balloons()
                    elif not check.same_place:
                        st.warning(f"This doesn't look like the same place. {check.reason}")
                    else:
                        st.warning(f"Not clean yet, so the complaint stays open. {check.reason}")

        with st.expander("Got a complaint number from 1139 or the Suthra Punjab app?"):
            ref = st.text_input("Government complaint number", value=c.official_reference or "",
                                key=f"ref_{key}", max_chars=60)
            if st.button("Save number", key=f"save_ref_{key}"):
                tracker.set_official_reference(c.tracking_id, ref)
                st.toast("Saved. Both numbers are now linked.")
                st.rerun()

        st.markdown("#### Send it yourself too (optional)")
        ui.handoff_buttons(c)

    loc = c.report.location
    if loc:
        ui.show_map([c], center=(loc.lat, loc.lon), highlight_id=c.tracking_id, height=280,
                    key=f"map_track_{key}")


tab_id, tab_phone = st.tabs(["By tracking ID", "By mobile number"])
with tab_id:
    tid = st.text_input("Tracking ID", value=st.query_params.get("id", ""), placeholder="SAF-FSD-261218-K7Q2")
    if tid.strip():
        try:
            card(tracker.get_complaint(tid), "id")
        except SafaiError as exc:
            st.warning(exc.user_message)

with tab_phone:
    raw = st.text_input("Mobile number used when reporting", placeholder="03001234567")
    if raw.strip():
        try:
            phone = normalize_pk_phone(raw)
        except ValueError as exc:
            st.error(str(exc))
        else:
            mine = tracker.find_by_phone(phone)
            if not mine:
                st.info("No complaints found for this number.")
            for i, c in enumerate(mine):
                with st.expander(f"{c.tracking_id} · {c.draft.category} · {tracker.STATUS_LABELS[c.status]}"):
                    card(c, f"p{i}")

ui.footer()
