"""Splash screen shown once per visit. Display only: no app logic lives here.

The splash is plain HTML + CSS (no JavaScript), drawn on top of the page and faded out
automatically after ~2.8 s. Clicks pass through as soon as it fades.
"""
from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

import streamlit as st

SPLASH_IMAGE = Path(__file__).resolve().parent / "assets" / "splash.jpg"
SHOW_SECONDS = 2.8


@lru_cache(maxsize=1)
def _image_data_url() -> str:
    """Background photo served as a static file (keeps the splash tiny and instant)."""
    return "app/static/splash.jpg"
    try:
        return "data:image/jpeg;base64," + base64.b64encode(SPLASH_IMAGE.read_bytes()).decode("ascii")
    except OSError:
        return ""  # no image: the gradient alone still looks fine


_CSS = """
<style>
#safai-splash {
  position: fixed; inset: 0; z-index: 1000000;
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 0; padding: 24px; text-align: center; overflow: hidden;
  background:
    radial-gradient(ellipse at 50% 42%, rgba(16,120,72,.28) 0%, rgba(0,0,0,0) 55%),
    linear-gradient(180deg, rgba(3,22,14,.58) 0%, rgba(3,18,11,.74) 55%, rgba(2,12,7,.92) 100%),
    var(--safai-bg) center / cover no-repeat, #062b1b;
  font-family: "Source Sans Pro", "Segoe UI", system-ui, sans-serif;
  animation: safaiOut .7s ease __HIDE_AT__s forwards;
}
@keyframes safaiOut { to { opacity: 0; visibility: hidden; pointer-events: none; } }

#safai-splash .ring {
  position: relative; width: 116px; height: 116px; margin-bottom: 28px;
  animation: safaiRise .9s cubic-bezier(.2,.8,.2,1) both;
}
#safai-splash .ring::before {            /* spinning loader ring */
  content: ""; position: absolute; inset: 0; border-radius: 50%;
  background: conic-gradient(from 0deg, rgba(74,222,128,0) 0deg, #4ade80 300deg, #bbf7d0 360deg);
  -webkit-mask: radial-gradient(farthest-side, transparent calc(100% - 4px), #000 calc(100% - 3px));
          mask: radial-gradient(farthest-side, transparent calc(100% - 4px), #000 calc(100% - 3px));
  animation: safaiSpin 1.1s linear infinite;
  filter: drop-shadow(0 0 10px rgba(74,222,128,.8));
}
#safai-splash .ring::after {             /* soft glow behind the logo */
  content: ""; position: absolute; inset: 14px; border-radius: 50%;
  background: radial-gradient(circle, rgba(34,197,94,.35), rgba(34,197,94,0) 70%);
  animation: safaiPulse 1.8s ease-in-out infinite;
}
#safai-splash .logo {
  position: absolute; inset: 16px; border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  background: rgba(6,40,25,.55); backdrop-filter: blur(4px);
  border: 1px solid rgba(134,239,172,.35);
  font-size: 46px; line-height: 1; z-index: 1;
}
#safai-splash .title {
  margin: 0; padding: 0; color: #ffffff !important; font-weight: 800;
  font-size: clamp(2.3rem, 7.5vw, 4.4rem); letter-spacing: .16em; line-height: 1.05;
  text-shadow: 0 0 18px rgba(74,222,128,.55), 0 0 42px rgba(34,197,94,.35), 0 2px 6px rgba(0,0,0,.5);
  animation: safaiRise .9s .15s cubic-bezier(.2,.8,.2,1) both;
}
#safai-splash .title span { color: #4ade80 !important; }
#safai-splash .urdu {
  margin-top: 10px; color: #bbf7d0; font-size: clamp(1.1rem, 3.6vw, 1.5rem);
  direction: rtl; opacity: .95; animation: safaiRise .9s .3s cubic-bezier(.2,.8,.2,1) both;
}
#safai-splash .tag {
  margin-top: 14px; color: rgba(255,255,255,.88); font-size: clamp(.95rem, 2.8vw, 1.15rem);
  letter-spacing: .04em; max-width: 44ch;
  animation: safaiRise .9s .45s cubic-bezier(.2,.8,.2,1) both;
}
#safai-splash .bar {
  margin-top: 30px; width: min(240px, 60vw); height: 4px; border-radius: 4px;
  background: rgba(255,255,255,.14); overflow: hidden;
  animation: safaiRise .9s .6s cubic-bezier(.2,.8,.2,1) both;
}
#safai-splash .bar i {
  display: block; height: 100%; width: 40%; border-radius: 4px;
  background: linear-gradient(90deg, #22c55e, #86efac);
  box-shadow: 0 0 12px rgba(74,222,128,.9);
  animation: safaiSlide 1.3s ease-in-out infinite;
}
#safai-splash .loading {
  margin-top: 12px; color: rgba(255,255,255,.7); font-size: .9rem; letter-spacing: .25em;
  text-transform: uppercase; animation: safaiBlink 1.4s ease-in-out infinite;
}
#safai-splash .foot {
  position: absolute; bottom: 22px; left: 0; right: 0;
  color: rgba(255,255,255,.55); font-size: .78rem; letter-spacing: .08em;
}
#safai-splash .leaf {
  position: absolute; bottom: -20px; width: 8px; height: 8px; border-radius: 50% 0 50% 0;
  background: #86efac; box-shadow: 0 0 10px 2px rgba(74,222,128,.7); opacity: 0;
  animation: safaiFloat 5s linear infinite;
}
#safai-splash .leaf.l1 { left: 10%; animation-delay: 0s; }
#safai-splash .leaf.l2 { left: 26%; animation-delay: 1.1s; width: 6px; height: 6px; }
#safai-splash .leaf.l3 { left: 47%; animation-delay: 2.2s; width: 5px; height: 5px; }
#safai-splash .leaf.l4 { left: 70%; animation-delay: .5s; }
#safai-splash .leaf.l5 { left: 88%; animation-delay: 1.6s; width: 6px; height: 6px; }

@keyframes safaiSpin  { to { transform: rotate(360deg); } }
@keyframes safaiPulse { 0%,100% { transform: scale(.9); opacity: .7; } 50% { transform: scale(1.08); opacity: 1; } }
@keyframes safaiRise  { from { opacity: 0; transform: translateY(18px); } to { opacity: 1; transform: none; } }
@keyframes safaiSlide { 0% { transform: translateX(-110%); } 100% { transform: translateX(260%); } }
@keyframes safaiBlink { 0%,100% { opacity: .45; } 50% { opacity: 1; } }
@keyframes safaiFloat {
  0% { transform: translateY(0) rotate(0); opacity: 0; } 15% { opacity: .9; }
  100% { transform: translateY(-110vh) rotate(260deg); opacity: 0; }
}
@media (prefers-reduced-motion: reduce) {
  #safai-splash *, #safai-splash *::before, #safai-splash *::after { animation: none !important; }
}
</style>
"""

_HTML = """
<div id="safai-splash" role="status" aria-label="Safai Agent is loading" style="--safai-bg: url('__IMG__');">
  <div class="ring"><div class="logo">♻️</div></div>
  <div class="title">SAFAI <span>AGENT</span></div>
  <div class="urdu">صفائی ایجنٹ</div>
  <div class="tag">Report garbage in one minute. AI handles the rest.</div>
  <div class="bar"><i></i></div>
  <div class="loading">Loading</div>
  <i class="leaf l1"></i><i class="leaf l2"></i><i class="leaf l3"></i><i class="leaf l4"></i><i class="leaf l5"></i>
  <div class="foot">Clean Punjab · AI-powered citizen reporting</div>
</div>
"""


def show_splash_once() -> None:
    """Draw the splash on the first page load of a browser session only."""
    if st.session_state.get("safai_splash_shown"):
        return
    st.session_state["safai_splash_shown"] = True
    css = _CSS.replace("__HIDE_AT__", str(SHOW_SECONDS))
    st.markdown(css + _HTML.replace("__IMG__", _image_data_url()), unsafe_allow_html=True)
