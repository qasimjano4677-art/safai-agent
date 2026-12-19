"""Mint-green visual theme matching the team's design screenshots. Styling only, no logic."""
from __future__ import annotations

import streamlit as st

_CSS = """
<style>
:root { --mint:#effaf4; --mint2:#dff3e8; --green:#0f9a68; --green-d:#0b7a52; --ink:#16302a; --muted:#5f7a70; }
.stApp { background: linear-gradient(180deg, #f4fcf7 0%, var(--mint) 100%); color: var(--ink); }
[data-testid="stHeader"] { background: rgba(244,252,247,.85); backdrop-filter: blur(6px); }
.block-container { padding-top: 4.2rem; max-width: 780px; }
h1, h2, h3 { color: var(--ink) !important; font-weight: 800 !important; letter-spacing: -.01em; }
h1 { font-size: 2.1rem !important; }
h3 { font-size: 1.25rem !important; }
/* brand bar */
.safai-brand { position: fixed; top: 0; left: 0; right: 0; z-index: 1000001; height: 3.2rem;
  display: flex; align-items: center; gap: .5rem; padding: 0 1.2rem;
  background: rgba(255,255,255,.92); border-bottom: 1px solid var(--mint2); backdrop-filter: blur(8px);
  font-weight: 800; color: var(--ink); font-size: 1.05rem; pointer-events: none; }
.safai-brand b { color: var(--green); }
.safai-brand .dot { width: 28px; height: 28px; border-radius: 9px; display: grid; place-items: center;
  background: linear-gradient(135deg, #12b07a, #0b7a52); color: #fff; font-size: 15px; }
/* cards: bordered containers, expanders, forms, alerts */
[data-testid="stVerticalBlockBorderWrapper"], [data-testid="stExpander"] details, [data-testid="stForm"] {
  background: #fff; border: 1px solid var(--mint2) !important; border-radius: 18px !important;
  box-shadow: 0 6px 22px rgba(15,154,104,.07); }
[data-testid="stForm"] { padding: 1.1rem 1.2rem; }
[data-testid="stAlert"] { border-radius: 14px; }
/* buttons: green pills */
.stButton button, .stFormSubmitButton button, .stLinkButton a, .stDownloadButton button {
  border-radius: 999px !important; font-weight: 700 !important; padding: .55rem 1.2rem !important;
  border: 1px solid var(--mint2) !important; transition: transform .08s ease, box-shadow .2s ease; }
.stButton button[kind="primary"], .stFormSubmitButton button[kind="primaryFormSubmit"],
.stFormSubmitButton button[kind="primary"] {
  background: linear-gradient(135deg, #12b07a, #0b7a52) !important; color: #fff !important; border: none !important;
  box-shadow: 0 8px 18px rgba(15,154,104,.28); }
.stButton button:hover, .stFormSubmitButton button:hover, .stLinkButton a:hover { transform: translateY(-1px); }
/* inputs */
.stTextInput input, .stTextArea textarea, [data-baseweb="select"] > div {
  border-radius: 14px !important; background: #f7fcf9 !important; }
[data-testid="stFileUploaderDropzone"] { border-radius: 18px; border: 2px dashed #9fdcbf; background: #f7fcf9; }
/* tabs as pills */
[data-baseweb="tab-list"] { gap: .4rem; }
[data-baseweb="tab"] { border-radius: 999px !important; padding: .3rem .9rem !important; background: #fff;
  border: 1px solid var(--mint2) !important; }
[data-baseweb="tab"][aria-selected="true"] { background: var(--green) !important; color: #fff !important; }
[data-baseweb="tab-highlight"], [data-baseweb="tab-border"] { display: none; }
/* metrics as stat cards */
[data-testid="stMetric"] { background: #fff; border: 1px solid var(--mint2); border-radius: 16px;
  padding: .7rem .9rem; box-shadow: 0 6px 18px rgba(15,154,104,.06); }
[data-testid="stMetricValue"] { color: var(--green-d); font-weight: 800; }
/* sidebar */
[data-testid="stSidebar"] { background: #ffffff; border-right: 1px solid var(--mint2); }
[data-testid="stSidebarNav"] a { border-radius: 12px; }
[data-testid="stSidebarNav"] a[aria-current="page"] { background: var(--mint2); }
.stButton button:not([kind="primary"]), .stFormSubmitButton button:not([kind*="primary"]),
.stLinkButton a, .stDownloadButton button {
  background: #ffffff !important; color: #0b7a52 !important;
  border: 2px solid #0f9a68 !important; box-shadow: 0 4px 12px rgba(15,154,104,.12) !important; }
.stButton button:not([kind="primary"]):hover, .stLinkButton a:hover {
  background: #e9fbf2 !important; border-color: #0b7a52 !important; }
.stButton button p, .stLinkButton a p { color: inherit !important; font-weight: 700 !important; }
code { color: var(--green-d) !important; background: var(--mint) !important; border-radius: 8px; }
hr { border-color: var(--mint2) !important; }
iframe { border-radius: 16px; }
.safai-hero{position:relative;overflow:hidden;border-radius:22px;padding:26px 24px 24px;margin:4px 0 18px;
 background:radial-gradient(ellipse at 85% 10%,rgba(74,222,128,.35),transparent 55%),
 linear-gradient(135deg,#06331f 0%,#0b5a3a 55%,#0f9a68 100%);color:#fff;box-shadow:0 14px 34px rgba(6,51,31,.28);
 animation:safaiIn .6s ease both}
.safai-hero h1{color:#fff!important;font-size:2rem!important;margin:0 0 6px;letter-spacing:.02em}
.safai-hero h1 span{color:#86efac}
.safai-hero p{margin:0;color:rgba(255,255,255,.88);font-size:1.02rem}
.safai-hero .steps{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
.safai-hero .steps b{background:rgba(255,255,255,.12);border:1px solid rgba(134,239,172,.35);border-radius:999px;padding:5px 12px;font-size:.85rem;font-weight:600}
.safai-hero .glow{position:absolute;right:-30px;bottom:-40px;font-size:120px;opacity:.12;animation:heroSpin 18s linear infinite}
@keyframes heroSpin{to{transform:rotate(360deg)}}
@keyframes safaiIn{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
.safai-sec{display:flex;align-items:center;gap:12px;margin:22px 0 8px}
.safai-sec .n{width:34px;height:34px;border-radius:50%;display:grid;place-items:center;flex:none;
 background:linear-gradient(135deg,#12b07a,#0b7a52);color:#fff;font-weight:800;box-shadow:0 6px 14px rgba(15,154,104,.3)}
.safai-sec .t{font-size:1.3rem;font-weight:800;color:#16302a}
.safai-sec .u{color:#5f7a70;font-size:1rem;margin-left:auto;direction:rtl}
.safai-id{border-radius:20px;padding:18px;text-align:center;margin:8px 0 14px;
 background:linear-gradient(135deg,#e9fbf2,#d4f5e4);border:2px solid #34d399;box-shadow:0 10px 26px rgba(15,154,104,.18)}
.safai-id small{color:#0b7a52;font-weight:700;letter-spacing:.12em}
.safai-id div{font-size:1.7rem;font-weight:800;color:#06331f;letter-spacing:.06em;margin-top:4px}
.safai-foot{margin-top:28px;border-radius:22px;padding:22px 20px;text-align:center;
 background:linear-gradient(135deg,#06331f,#0b5a3a);color:rgba(255,255,255,.85);font-size:.85rem;line-height:1.6}
.safai-foot b{color:#86efac}
</style>
<div class="safai-brand"><span class="dot">♻</span>Safai<b>Agent</b></div>
"""


def apply_theme() -> None:
    """Inject the shared theme (call once per page run)."""
    st.markdown(_CSS, unsafe_allow_html=True)


def page_header(title: str, subtitle: str, accent: str = "", steps: tuple[str, ...] = ()) -> None:
    """Dark green banner at the top of a page."""
    import html as _h

    chips = "".join(f"<b>{_h.escape(x)}</b>" for x in steps)
    st.markdown(
        f"<div class='safai-hero'><div class='glow'>♻</div><h1>{_h.escape(title)} <span>{_h.escape(accent)}</span></h1>"
        f"<p>{_h.escape(subtitle)}</p>" + (f"<div class='steps'>{chips}</div>" if chips else "") + "</div>",
        unsafe_allow_html=True)


def hero() -> None:
    """Report page banner."""
    page_header("♻️ Safai", "Report garbage in your area in 1 minute. AI does the rest.", "Agent",
                ("📸 Photo", "🤖 AI complaint", "📨 Emailed", "📍 Tracked until clean"))


def section(number: int, title: str, urdu: str = "") -> None:
    """Numbered section title with a green circle."""
    st.markdown(f"<div class='safai-sec'><span class='n'>{number}</span><span class='t'>{title}</span>"
                f"<span class='u'>{urdu}</span></div>", unsafe_allow_html=True)


def tracking_card(tracking_id: str) -> None:
    """Highlighted tracking ID."""
    st.markdown(f"<div class='safai-id'><small>YOUR TRACKING ID</small><div>{tracking_id}</div></div>",
                unsafe_allow_html=True)
