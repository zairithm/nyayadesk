"""Visual theme: soft lavender canvas, serif display type, dark pill buttons.

Colours were chosen to meet WCAG 2.1 AA contrast (4.5:1 for body text) on the
light canvas. A high-contrast mode raises everything to AAA-like levels.
"""
from __future__ import annotations

from typing import Any

import plotly.graph_objects as go
import streamlit as st

INK = "#16141f"          # body text, 16.9:1 on white
MUTED = "#4a4659"        # secondary text, 8.6:1 on white
BULL = "#11734b"         # 5.9:1 on white
BEAR = "#b3261e"         # 6.0:1 on white
SKEPTIC = "#5b45b8"      # 6.6:1 on white
NEUTRAL = "#5f5b6b"
ACTION_COLOUR = {"BUY": BULL, "AVOID": BEAR, "HOLD": NEUTRAL}

_BASE = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=Inter:wght@400;500;600;700&display=swap');

html, body, .stMarkdown, .stMarkdown p, .stMarkdown li, label, button, input, textarea, [data-testid="stMetricValue"] {{
  font-family: 'Inter', system-ui, -apple-system, 'Segoe UI', sans-serif !important;
}}
[data-testid="stAppViewContainer"] {{
  background:
    radial-gradient(1200px 600px at 85% -10%, rgba(196,170,255,.45), transparent 60%),
    radial-gradient(900px 500px at -10% 10%, rgba(255,192,226,.40), transparent 55%),
    linear-gradient(180deg, #fbf9ff 0%, #f5f1ff 100%);
  color: {INK};
}}
[data-testid="stHeader"] {{ background: transparent; }}
[data-testid="stSidebar"] {{ background: rgba(255,255,255,.72); backdrop-filter: blur(12px);
  border-right: 1px solid rgba(22,20,31,.08); }}
.block-container {{ padding-top: 1.2rem; max-width: 1240px; }}

/* nav bar */
.nd-nav {{ display:flex; align-items:center; justify-content:space-between; padding: 6px 2px 18px; }}
.nd-brand {{ display:flex; align-items:center; gap:10px; font-weight:700; font-size:1.05rem; color:{INK}; }}
.nd-mark {{ width:30px; height:30px; border-radius:9px; background:{INK}; color:#fff; display:grid;
  place-items:center; font-family:'Instrument Serif', Georgia, serif; font-size:1.2rem; }}
.nd-links {{ display:flex; gap:22px; font-size:.92rem; color:{MUTED}; font-weight:500; }}
.nd-pill {{ background:{INK}; color:#fff !important; padding:8px 16px; border-radius:10px; font-weight:600;
  font-size:.88rem; text-decoration:none; }}

/* hero */
.nd-hero {{ display:grid; grid-template-columns: 1.25fr 1fr; gap: 40px; align-items:center; padding: 18px 0 26px; }}
.nd-hero h1.nd-h1, h1.nd-h1, .nd-h1 {{
  font-family:'Instrument Serif', Georgia, 'Times New Roman', serif !important;
  font-weight:400 !important; color:{INK};
  padding: 0 !important;
  font-size: clamp(2.6rem, 5.2vw, 4.4rem); line-height: 1.0; letter-spacing:-.02em; margin:0; }}
.nd-h1 em {{ font-family: inherit !important; font-style: italic; color:{SKEPTIC}; }}
.nd-lede {{ color:{MUTED}; font-size:1.08rem; line-height:1.55; margin: 0 0 14px; }}
.nd-fine {{ color:{MUTED}; font-size:.8rem; }}
.nd-statrow {{ display:grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap:10px; margin-top: 8px; }}
.nd-stat {{ background:#fff; border:1px solid rgba(22,20,31,.08); border-radius:14px; padding:10px 14px;
  box-shadow: 0 6px 24px rgba(91,69,184,.08); }}
.nd-stat b {{ display:block; font-size:1.35rem; color:{INK}; }}
.nd-stat span {{ font-size:.78rem; color:{MUTED}; }}

/* cards */
.nd-card {{ background:#fff; border:1px solid rgba(22,20,31,.08); border-radius:16px; padding:14px 16px;
  margin: 8px 0; box-shadow: 0 8px 28px rgba(22,20,31,.05); color:{INK}; }}
.nd-card h4 {{ margin: 0 0 4px; font-size: 1rem; }}
.nd-bull {{ border-left: 5px solid {BULL}; }}
.nd-bear {{ border-left: 5px solid {BEAR}; }}
.nd-skep {{ border-left: 5px solid {SKEPTIC}; }}
.nd-quar {{ border-left: 5px solid {BEAR}; background: #fff7f6; }}
.nd-adm  {{ border-left: 5px solid {BULL}; }}
.nd-struck {{ text-decoration: line-through; text-decoration-thickness: 2px; }}
.nd-quote {{ font-style: italic; color:{MUTED}; font-size:.9rem; margin-top:4px; }}
.nd-ruling {{ font-size:.88rem; margin-top:4px; color:{INK}; }}
.nd-tag {{ display:inline-block; padding: 2px 9px; border-radius: 999px; font-size:.76rem; margin: 0 4px 2px 0;
  background:#f1ecfb; color:{INK}; border:1px solid rgba(22,20,31,.08); font-weight:500; }}
.nd-tag.ok {{ background:#e6f4ec; color:{BULL}; }}
.nd-tag.no {{ background:#fdeceb; color:{BEAR}; }}
h2.nd-section, .nd-section {{ font-family:'Instrument Serif', Georgia, serif !important; font-size: 2.1rem !important;
  font-weight:400 !important; color:{INK}; padding: 0 !important;
  margin: 18px 0 4px; }}

/* streamlit widgets */
.stButton > button, .stDownloadButton > button, .stFormSubmitButton > button {{
  border-radius: 10px; font-weight: 600; border: 1px solid rgba(22,20,31,.18); }}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"] {{
  background:{INK}; color:#fff; border-color:{INK}; }}
.stButton > button:focus-visible, a:focus-visible, [role="tab"]:focus-visible {{
  outline: 3px solid {SKEPTIC} !important; outline-offset: 2px; }}
.stTabs [role="tab"] {{ font-weight: 600; }}
.stTabs [aria-selected="true"] {{ color:{INK}; }}
a {{ color:{SKEPTIC}; text-underline-offset: 3px; }}
@media (max-width: 900px) {{ .nd-hero {{ grid-template-columns: 1fr; }} .nd-links {{ display:none; }} }}
@media (prefers-reduced-motion: reduce) {{ * {{ transition: none !important; animation: none !important; }} }}
</style>
"""

_HIGH_CONTRAST = f"""
<style>
[data-testid="stAppViewContainer"] {{ background: #ffffff !important; }}
.nd-card, .nd-stat {{ border: 2px solid {INK} !important; box-shadow: none !important; }}
.nd-lede, .nd-fine, .nd-quote, .nd-stat span, .nd-links {{ color: {INK} !important; }}
.nd-tag {{ border: 1px solid {INK}; }}
a {{ text-decoration: underline !important; }}
</style>
"""


def inject(high_contrast: bool = False) -> None:
    """Apply the theme (and optional high-contrast overrides) to the page."""
    st.markdown(_BASE, unsafe_allow_html=True)
    if high_contrast:
        st.markdown(_HIGH_CONTRAST, unsafe_allow_html=True)


def plotly_layout(fig: go.Figure, height: int = 300, **kw: Any) -> go.Figure:
    """Shared chart styling: transparent background, readable ink, no clutter."""
    fig.update_layout(height=height, margin={"l": 10, "r": 10, "t": 30, "b": 10}, paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(255,255,255,.7)",
                      font={"family": "Inter, sans-serif", "color": INK, "size": 13}, **kw)
    fig.update_xaxes(gridcolor="rgba(22,20,31,.06)")
    fig.update_yaxes(gridcolor="rgba(22,20,31,.08)")
    return fig
