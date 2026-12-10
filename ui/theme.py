"""Visual theme: soft lavender canvas, serif display type, dark pill buttons.

Colours were chosen to meet WCAG 2.1 AA contrast (4.5:1 for body text) on the
light canvas. A high-contrast mode raises everything to AAA-like levels.
"""
from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

import plotly.graph_objects as go
import streamlit as st

from nyaya.models import Action

INK = "#16141f"          # body text, 16.9:1 on white
MUTED = "#4a4659"        # secondary text, 8.6:1 on white
BULL = "#11734b"         # 5.9:1 on white
BEAR = "#b3261e"         # 6.0:1 on white
SKEPTIC = "#5b45b8"      # 6.6:1 on white
NEUTRAL = "#5f5b6b"
ACTION_COLOUR = {Action.BUY: BULL, Action.AVOID: BEAR, Action.HOLD: NEUTRAL}

STYLES_DIR = Path(__file__).parent / "styles"


@cache
def _css(name: str) -> str:
    """Read one stylesheet from ui/styles (cached for the life of the process)."""
    return (STYLES_DIR / name).read_text(encoding="utf-8")


def _palette_vars() -> str:
    """The palette as CSS custom properties, so stylesheets never hard-code a colour."""
    palette = {"ink": INK, "muted": MUTED, "bull": BULL, "bear": BEAR, "skeptic": SKEPTIC}
    return ":root {" + " ".join(f"--nd-{k}: {v};" for k, v in palette.items()) + "}"


def inject(*, high_contrast: bool = False) -> None:
    """Apply the theme (and optional high-contrast overrides) to the page."""
    st.markdown(f"<style>{_css('base.css')} {_palette_vars()}</style>", unsafe_allow_html=True)
    if high_contrast:
        st.markdown(f"<style>{_css('high_contrast.css')}</style>", unsafe_allow_html=True)


def plotly_layout(fig: go.Figure, height: int = 300, **kw: Any) -> go.Figure:
    """Shared chart styling: transparent background, readable ink, no clutter."""
    fig.update_layout(height=height, margin={"l": 10, "r": 10, "t": 30, "b": 10}, paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(255,255,255,.7)",
                      font={"family": "Inter, sans-serif", "color": INK, "size": 13}, **kw)
    fig.update_xaxes(gridcolor="rgba(22,20,31,.06)")
    fig.update_yaxes(gridcolor="rgba(22,20,31,.08)")
    return fig
