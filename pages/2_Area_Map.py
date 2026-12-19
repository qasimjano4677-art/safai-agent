"""Public map, area statistics and the 'Near me' feed. Never shows names or phone numbers."""
from __future__ import annotations

import base64

import streamlit as st

import ui_helpers as ui
from agents import tracker
from core.exceptions import SafaiError
from core.schemas import OPEN_STATUSES, ComplaintStatus
from core.utils import haversine_m, normalize_pk_phone

ui.setup_page("Area map")
from ui_theme import page_header

page_header("🗺️ Area", "Every reported spot, live. Black pins are overdue.", "map")

s = tracker.stats()
open_count = sum(s["by_status"][st_.value] for st_ in OPEN_STATUSES)
cols = st.columns(4)
cols[0].metric("Reports", s["total"])
cols[1].metric("Open", open_count)
cols[2].metric("Overdue", s["overdue"])
cols[3].metric("Resolved", f"{int(s['resolved_rate'] * 100)}%")

labels = {st_: tracker.STATUS_LABELS[st_] for st_ in ComplaintStatus}
chosen = st.multiselect("Show", list(labels), default=list(OPEN_STATUSES) + [ComplaintStatus.RESOLVED],
                        format_func=labels.get)
all_c = tracker.list_all(limit=2000)
districts = sorted({c.report.location.district for c in all_c if c.report.location and c.report.location.district})
district = st.selectbox("District", ["All"] + districts)
shown = [c for c in all_c if c.status in chosen
         and (district == "All" or (c.report.location and c.report.location.district == district))]
ui.show_map(shown, height=480, key="map_area")
st.caption(f"{len(shown)} reports shown. Black pins are overdue (not cleaned within "
           f"{tracker.get_settings().escalation_hours} hours).")

st.subheader("📍 Near me")
loc = ui.location_picker("nearby")
if loc:
    nearby = tracker.list_nearby(loc.lat, loc.lon)
    if not nearby:
        st.success("No open reports within 1 km. 🎉")
    for i, c in enumerate(nearby):
        v = tracker.public_view(c)
        dist = int(haversine_m(loc.lat, loc.lon, v["lat"], v["lon"]))
        with st.container(border=True):
            left, right = st.columns([1, 2])
            if v["thumbnail_b64"]:
                left.image(base64.b64decode(v["thumbnail_b64"]), width="stretch")
            right.markdown(f"**{v['category']}** · {dist} m away  \n{v['area'] or ''} · {v['status_label']}"
                           + (" · ⚠️ overdue" if v["is_overdue"] else "")
                           + f"  \n<span style='color:gray'>{v['created_at']} · 👍 {v['upvotes']}</span>",
                           unsafe_allow_html=True)
            if right.button("👍 I see this too", key=f"up_{i}"):
                st.session_state["safai_upvote_target"] = v["tracking_id"]
            right.page_link("pages/1_Track_Complaint.py", label="Open / upload after photo",
                            query_params={"id": v["tracking_id"]})

target = st.session_state.get("safai_upvote_target")
if target:
    raw = st.text_input("Your mobile number (counted once, never shown)",
                        value=st.session_state.get("safai_my_phone", ""), key="upvote_phone")
    if st.button("Confirm 👍", type="primary"):
        try:
            phone = normalize_pk_phone(raw)
            c = tracker.upvote(target, phone)
            st.session_state["safai_my_phone"] = phone
            st.session_state.pop("safai_upvote_target", None)
            st.toast(f"Thanks! {c.upvotes} neighbours have confirmed this.")
            st.rerun()
        except (ValueError, SafaiError) as exc:
            st.error(getattr(exc, "user_message", str(exc)))

ui.footer()
