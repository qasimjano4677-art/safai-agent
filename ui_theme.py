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
code { color: var(--green-d) !important; background: var(--mint) !important; border-radius: 8px; }
hr { border-color: var(--mint2) !important; }
iframe { border-radius: 16px; }
</style>
<div class="safai-brand"><span class="dot">♻</span>Safai<b>Agent</b></div>
"""


def apply_theme() -> None:
    """Inject the shared theme (call once per page run)."""
    st.markdown(_CSS, unsafe_allow_html=True)

_HERO = """
<style>
.safai-hero{position:relative;overflow:hidden;border-radius:22px;padding:28px 24px 26px;margin:4px 0 18px;
 background:radial-gradient(ellipse at 85% 10%,rgba(74,222,128,.35),transparent 55%),
 linear-gradient(135deg,#06331f 0%,#0b5a3a 55%,#0f9a68 100%);color:#fff;box-shadow:0 14px 34px rgba(6,51,31,.28)}
.safai-hero h1{color:#fff!important;font-size:2rem!important;margin:0 0 6px;letter-spacing:.02em}
.safai-hero h1 span{color:#86efac}
.safai-hero p{margin:0;color:rgba(255,255,255,.88);font-size:1.02rem}
.safai-hero .steps{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
.safai-hero .steps b{background:rgba(255,255,255,.12);border:1px solid rgba(134,239,172,.35);
 border-radius:999px;padding:5px 12px;font-size:.85rem;font-weight:600}
.safai-hero .glow{position:absolute;right:-30px;bottom:-40px;font-size:120px;opacity:.12;animation:heroSpin 18s linear infinite}
@keyframes heroSpin{to{transform:rotate(360deg)}}
.safai-foot{margin-top:28px;border-radius:22px;padding:22px 20px;text-align:center;
 background:linear-gradient(135deg,#06331f,#0b5a3a);color:rgba(255,255,255,.85);font-size:.85rem;line-height:1.6}
.safai-foot b{color:#86efac}
</style>
<div class="safai-hero"><div class="glow">♻</div>
<h1>♻️ Safai <span>Agent</span></h1>
<p>Report garbage in your area in 1 minute. AI does the rest.</p>
<div class="steps"><b>📸 Photo</b><b>🤖 AI complaint</b><b>📨 Emailed</b><b>📍 Tracked until clean</b></div>
</div>
"""


def hero() -> None:
    """Dark green header banner for the Report page."""
    st.markdown(_HERO, unsafe_allow_html=True)