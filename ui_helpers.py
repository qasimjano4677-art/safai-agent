"""Shared Streamlit helpers: page setup, sidebar, footer, badges, location, complaint card."""
from __future__ import annotations

import base64
import html
import logging
from typing import Optional

import streamlit as st

from agents import tracker
from core import llm_gateway
from core.schemas import Complaint, ComplaintStatus, GeoLocation, LocationSource, Severity
from core.utils import to_pk_time

DISCLAIMER = ("Safai Agent is an independent student project, not affiliated with the Government of "
              "Punjab or Suthra Punjab. For urgent issues call 1139.")
SEVERITY_COLORS = {Severity.LOW: "#2e7d32", Severity.MEDIUM: "#b8860b",
                   Severity.HIGH: "#e65100", Severity.CRITICAL: "#c62828"}
STATUS_ICONS = {ComplaintStatus.SUBMITTED: "📝", ComplaintStatus.FORWARDED: "📨",
                ComplaintStatus.IN_PROGRESS: "🚛", ComplaintStatus.RESOLVED: "✅",
                ComplaintStatus.REJECTED: "⛔"}
WASTE_LABELS = {
    "household_garbage": "Household garbage", "overflowing_bin": "Overflowing bin",
    "construction_debris": "Construction debris", "clogged_drain": "Clogged drain",
    "open_plot_dumping": "Open plot dumping", "burning_waste": "Burning waste",
    "dead_animal": "Dead animal", "medical_waste": "Medical waste",
    "plastic_litter": "Plastic litter", "other": "Other",
}


def setup_page(title: str) -> None:
    """Page config, logging and the shared sidebar."""
    st.set_page_config(page_title=f"{title} · Safai Agent", page_icon="♻️", layout="centered")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    from ui_splash import show_splash_once

    show_splash_once()
    from ui_theme import apply_theme

    apply_theme()
    llm_gateway.set_session_keys(st.session_state.get("safai_user_keys", {}))
    with st.sidebar:
        st.markdown("### ♻️ Safai Agent")
        st.caption("Report garbage in 1 minute. AI writes the complaint, emails the department, "
                   "follows up, and confirms the cleanup.")
        if llm_gateway.all_unavailable():
            st.warning("All AI services are busy. Add your own free key below.")
        with st.expander("AI status"):
            usage = llm_gateway.usage_stats()
            for p in llm_gateway.provider_status():
                if not p["configured"]:
                    dot, note = "⚪", "not configured"
                elif p["cooling_down"]:
                    dot, note = "🟡", f"cooling down {p['seconds_left']}s"
                else:
                    dot, note = "🟢", f"ready · {p['keys']} key(s)" + (" · incl. yours" if p["personal_key"] else "")
                u = usage[p["provider"]]
                st.markdown(f"{dot} **{p['provider'].title()}**: {note}  \n"
                            f"<span style='font-size:0.75rem;color:gray'>{html.escape(p['model'])} · "
                            f"{u['ok']} ok · {u['rate_limited']} limited · {u['failed'] - u['rate_limited']} other errors</span>",
                            unsafe_allow_html=True)
        with st.expander("🔑 Use your own API key"):
            own_key_panel("side")


GUIDE = """**Get a free key in 2 minutes**

**Gemini (recommended)**
1. Open [aistudio.google.com/apikey](https://aistudio.google.com/apikey) and sign in with Google.
2. Click **Create API key** and copy it.

**Groq (alternative)**
1. Open [console.groq.com/keys](https://console.groq.com/keys) and sign in.
2. Click **Create API Key** and copy it.

Then paste it below, choose the provider, and press **Test & save**.

🔒 Your key is used only for your own requests during this visit. It is never saved,
never shown to anyone else, and is forgotten when you close the tab."""


def own_key_panel(prefix: str) -> None:
    """Let a visitor add a personal key (kept only in their own session)."""
    keys = st.session_state.setdefault("safai_user_keys", {})
    st.markdown(GUIDE)
    provider = st.selectbox("Provider", ["gemini", "groq", "openrouter"], key=f"{prefix}_prov",
                            format_func=str.title)
    key = st.text_input("API key", type="password", key=f"{prefix}_key", autocomplete="off")
    c1, c2 = st.columns(2)
    if c1.button("Test & save", key=f"{prefix}_save", type="primary", width="stretch"):
        with st.spinner("Testing your key…"):
            ok, msg = llm_gateway.test_key(provider, key)
        if ok:
            keys[provider] = key.strip()
            llm_gateway.set_session_keys(keys)
            st.success(msg)
        else:
            st.error(msg)
    if keys and c2.button("Remove my key", key=f"{prefix}_rm", width="stretch"):
        keys.clear()
        llm_gateway.set_session_keys({})
        st.info("Your key was removed.")
    if keys:
        st.caption("Active for this visit: " + ", ".join(k.title() for k in keys))


def ai_unavailable_help(prefix: str) -> None:
    """Shown when every AI key (shared and personal) failed."""
    st.error("🤖 All our free AI services are busy or have reached today's limit.")
    st.markdown("You can **wait a minute and try again**, or **add your own free key** to continue now. "
                "Your photo and details are kept, so just press Submit again afterwards.")
    with st.expander("🔑 Add your own free API key (step by step)", expanded=True):
        own_key_panel(prefix)


def footer() -> None:
    st.markdown(
        "<div class='safai-foot'><b>♻️ Safai Agent</b> · Cleaner streets, faster action<br>"
        f"{html.escape(DISCLAIMER)}</div>", unsafe_allow_html=True)


def badge(text: str, color: str) -> str:
    """Small coloured pill (HTML)."""
    return (f"<span style='background:{color};color:white;padding:2px 10px;border-radius:12px;"
            f"font-size:0.85rem;font-weight:600'>{html.escape(text)}</span>")


def severity_badge(sev: Severity) -> str:
    return badge(sev.value.title(), SEVERITY_COLORS[sev])


def status_badge(c: Complaint) -> str:
    color = {"submitted": "#c62828", "forwarded": "#ef6c00", "in_progress": "#1565c0",
             "resolved": "#2e7d32", "rejected": "#616161"}[c.status.value]
    text = f"{STATUS_ICONS[c.status]} {tracker.STATUS_LABELS[c.status]}"
    out = badge(text, color)
    if tracker.is_overdue(c):
        out += " " + badge("⚠️ Overdue", "#212121")
    return out


def show_thumb(b64: Optional[str], caption: str = "") -> None:
    if b64:
        st.image(base64.b64decode(b64), caption=caption or None, width="stretch")


def pk_time(dt) -> str:
    return to_pk_time(dt).strftime("%d %b %Y, %I:%M %p")


def location_picker(key: str) -> Optional[GeoLocation]:
    """'Use my location' button backed by browser GPS. Returns the stored GeoLocation or None."""
    state_key = f"safai_loc_{key}"
    asking_key = f"safai_loc_asking_{key}"
    if st.button("📍 Use my location", key=f"btn_{key}", width="stretch"):
        st.session_state[asking_key] = True
    if st.session_state.get(asking_key):
        from streamlit_js_eval import get_geolocation

        result = get_geolocation(component_key=f"geo_{key}")
        if result is None:
            st.caption("Waiting for your browser… allow location access if asked.")
        elif isinstance(result, dict) and "coords" in result:
            c = result["coords"]
            st.session_state[state_key] = GeoLocation(lat=float(c["latitude"]), lon=float(c["longitude"]),
                                                      source=LocationSource.BROWSER)
            st.session_state[f"safai_acc_{key}"] = c.get("accuracy")
            st.session_state[asking_key] = False
        else:
            st.warning("Location permission was denied or unavailable. Type a nearby landmark instead.")
            st.session_state[asking_key] = False
    loc: Optional[GeoLocation] = st.session_state.get(state_key)
    if loc:
        acc = st.session_state.get(f"safai_acc_{key}")
        st.success(f"Location captured: {loc.lat:.5f}, {loc.lon:.5f}"
                   + (f" (±{int(acc)} m)" if acc else ""))
    return loc


def show_map(complaints: list[Complaint], center=None, highlight_id=None, height: int = 320,
             key: str = "map") -> None:
    from streamlit_folium import st_folium

    from services.map_utils import build_map

    st_folium(build_map(complaints, center=center, highlight_id=highlight_id), height=height,
              use_container_width=True, returned_objects=[], key=key)


def handoff_buttons(c: Complaint) -> None:
    """Manual backup channels for the citizen."""
    h = c.draft.handoff
    cols = st.columns(2)
    cols[0].link_button(f"📞 Call {c.draft.department.helpline}", h.call_uri, width="stretch")
    cols[1].link_button("💬 Share on WhatsApp", h.whatsapp_url, width="stretch")
    if h.mailto_url:
        st.link_button("✉️ Open in my email app", h.mailto_url, width="stretch")
    with st.expander("📋 Copy the complaint text (paste it in the Suthra Punjab app)"):
        st.code(h.copy_text, language=None, wrap_lines=True)


def complaint_text(c: Complaint) -> None:
    tab_en, tab_ur = st.tabs(["English", "اردو"])
    with tab_en:
        st.markdown(f"**{html.escape(c.draft.subject)}**")
        st.text(c.draft.body_en)
    with tab_ur:
        st.markdown(f"<div dir='rtl' style='font-size:1.1rem;line-height:2;white-space:pre-wrap'>"
                    f"{html.escape(c.draft.body_ur)}</div>", unsafe_allow_html=True)
    if c.draft.llm_provider == "template":
        st.caption("Written from our standard template (AI was busy).")
    else:
        st.caption(f"Written by AI ({c.draft.llm_provider}).")


def timeline(c: Complaint) -> None:
    for ev in c.status_history:
        who = {"system": "Safai Agent", "officer": "Department", "citizen": "Citizen", "ai": "AI check"}.get(ev.by, ev.by)
        note = f" — {html.escape(ev.note)}" if ev.note else ""
        st.markdown(f"{STATUS_ICONS[ev.status]} **{tracker.STATUS_LABELS[ev.status]}** · "
                    f"<span style='color:gray'>{pk_time(ev.at)} · {who}</span>{note}",
                    unsafe_allow_html=True)


def findings(c: Complaint) -> None:
    r = c.report
    types = ", ".join(WASTE_LABELS.get(t.value, t.value) for t in r.waste_types)
    st.markdown(f"**{html.escape(c.draft.category)}** &nbsp; {severity_badge(r.severity)}", unsafe_allow_html=True)
    st.markdown(f"- **What:** {html.escape(types)}  \n- **Amount:** {html.escape(r.estimated_volume)}  \n"
                + (f"- **Hazards:** {html.escape(', '.join(r.hazards))}  \n" if r.hazards else "")
                + f"- **AI says:** {html.escape(r.description)}  \n"
                + (f"- **Where:** {html.escape(r.location.address or f'{r.location.lat:.5f}, {r.location.lon:.5f}')}"
                   if r.location else ""))
