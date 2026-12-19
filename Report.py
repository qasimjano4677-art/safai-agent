"""Safai Agent — Report page (home)."""
from __future__ import annotations

import streamlit as st

import ui_helpers as ui
from agents import tracker
from core.config import get_settings
from core.pipeline import run_report_pipeline
from core.schemas import CitizenInfo, ComplaintStatus, PipelineResult
from core.utils import normalize_pk_phone

ui.setup_page("Report")

from ui_theme import hero, section, tracking_card

hero()

# ---------------------------------------------------------------- 1. photo
section(1, "Photo", "تصویر")
source = st.radio("Photo source", ["Upload", "Camera"], horizontal=True, label_visibility="collapsed")
upload = (st.file_uploader("Photo of the garbage", type=["jpg", "jpeg", "png", "webp", "heic"])
          if source == "Upload" else st.camera_input("Take a photo of the garbage"))
if upload is not None:
    st.session_state["safai_image_bytes"] = upload.getvalue()
    st.session_state["safai_image_name"] = getattr(upload, "name", "camera.jpg")
elif not st.session_state.get("safai_result"):
    st.session_state.pop("safai_image_bytes", None)  # photo removed before submitting
image_bytes = st.session_state.get("safai_image_bytes")
if image_bytes:
    st.image(image_bytes, width=240)
st.caption("Tip: photos sent through WhatsApp lose their location. Use the camera or tap 'Use my location'.")

# ---------------------------------------------------------------- 2. location
section(2, "Location", "مقام")
browser_loc = ui.location_picker("report")
landmark = st.text_input("Nearby landmark or address", autocomplete="off",
                         placeholder="e.g. Near Jinnah Colony Park, Faisalabad", max_chars=200)

# ---------------------------------------------------------------- 3. details
# A form reads every box at the moment Submit is pressed, so values filled in by
# browser autofill are picked up too (outside a form, Streamlit only sees typed text).
section(3, "Your details", "آپ کی معلومات")
with st.form("details", border=False):
    name = st.text_input("Your name", max_chars=80)
    phone_raw = st.text_input("Mobile number", placeholder="03001234567")
    email = st.text_input("Email for updates (optional)", placeholder="you@example.com", max_chars=120)
    confirm = st.checkbox("I confirm this photo is of a public place and I took it myself.")
    st.caption("🔒 Your name and number go only to the department in the complaint. "
               "They never appear on the public map.")
    submit = st.form_submit_button("🚀 Submit report", type="primary", width="stretch")

phone = None
if phone_raw.strip():
    try:
        phone = normalize_pk_phone(phone_raw)
    except ValueError:
        phone = None
missing = [label for ok, label in (
    (bool(image_bytes), "a photo (step 1; on a phone, wait until the photo preview appears)"),
    (len(name.strip()) >= 2, "your name"),
    (bool(phone), "a valid mobile number like 03001234567"),
    (confirm, "the confirmation tick"),
) if not ok]
if submit and missing:
    st.warning("Almost there! Please add: " + "; ".join(missing) + ".")
    submit = False

def run(bytes_: bytes) -> PipelineResult:
    try:
        citizen = CitizenInfo(name=name.strip(), phone=phone, landmark=landmark.strip() or None,
                              email=email.strip() or None)
    except Exception:  # noqa: BLE001 - pydantic validation (e.g. bad email)
        return PipelineResult(ok=False, error_code="BAD_INPUT",
                              user_message="Please check your details (name and email format).")
    with st.status("Working on your report…", expanded=True) as status:
        result = run_report_pipeline(bytes_, st.session_state.get("safai_image_name", "photo.jpg"),
                                     citizen, browser_location=browser_loc,
                                     manual_address=landmark.strip() or None, on_step=st.write)
        status.update(label="Report complete" if result.ok else "Report stopped",
                      state="complete" if result.ok else "error", expanded=False)
    return result


if submit and image_bytes:
    st.session_state["safai_result"] = run(image_bytes)

# ---------------------------------------------------------------- results
result: PipelineResult | None = st.session_state.get("safai_result")
if result is not None:
    st.divider()
    if result.ok and result.complaint:
        c = result.complaint
        if result.merged_into_existing:
            st.info(f"Someone already reported this spot. We added your confirmation "
                    f"(👍 {c.upvotes} neighbours). Tracking ID below.")
        else:
            st.success("Your complaint is registered. Save this tracking ID:")
            if st.session_state.get("safai_celebrated") != c.tracking_id:
                st.session_state["safai_celebrated"] = c.tracking_id
                st.balloons()
        tracking_card(c.tracking_id)
        st.code(c.tracking_id, language=None)
        if result.dispatched:
            demo = " (demo mode: sent to the team's test inbox)" if get_settings().demo_mode else ""
            st.success(f"📨 Emailed automatically to **{c.draft.department.name}**{demo}. "
                       f"If it isn't cleaned within {get_settings().escalation_hours} hours, "
                       "a reminder goes out automatically.")
        elif not result.merged_into_existing:
            st.warning("Automatic email isn't set up, so please send it yourself with one of the buttons below.")

        st.markdown("#### What the AI found")
        ui.findings(c)
        st.markdown("#### Your complaint")
        ui.complaint_text(c)
        st.markdown("#### Also send it yourself (optional)")
        ui.handoff_buttons(c)
        if c.status == ComplaintStatus.SUBMITTED and st.button("✅ I've sent it to the department", width="stretch"):
            c = tracker.update_status(c.tracking_id, ComplaintStatus.FORWARDED,
                                      note="Citizen handed off the complaint", by="citizen")
            result.complaint = c
            st.toast("Marked as sent. Thank you!")
        loc = c.report.location
        if loc:
            ui.show_map([c], center=(loc.lat, loc.lon), highlight_id=c.tracking_id, height=300, key="map_report")
        st.page_link("pages/1_Track_Complaint.py", label="Track this complaint →", icon="🔎",
                     query_params={"id": c.tracking_id})
        if st.button("Report another spot", width="stretch"):
            for k in ("safai_result", "safai_image_bytes", "safai_image_name"):
                st.session_state.pop(k, None)
            st.rerun()
    else:
        code = result.error_code
        if code == "NOT_WASTE":
            st.warning(f"🤔 {result.user_message}  \nTry another photo that clearly shows the garbage.")
        elif code == "NO_LOCATION":
            st.warning(f"📍 {result.user_message}  \nAdd a landmark above or tap 'Use my location', "
                       "then press Submit again (your photo is kept).")
        elif code == "LLM_UNAVAILABLE":
            ui.ai_unavailable_help("report")
        else:
            st.error(result.user_message or "Something went wrong.")

ui.footer()
