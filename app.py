"""NyayaDesk: the Market Courtroom. Streamlit entry point.

This file only wires things together: sidebar settings → cached data → pipeline → views.
"""
from __future__ import annotations

import logging
import os

import streamlit as st

from nyaya.explain import llm_available
from nyaya.market import UNIVERSE, load_news_many, load_prices, name_of
from nyaya.models import FeedItem
from nyaya.pipeline import DeskResult, run_desk
from nyaya.portfolio import RiskRules
from ui import components as ui
from ui import theme, views

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
st.set_page_config(page_title="NyayaDesk · Every headline, on trial", page_icon="⚖️", layout="wide")

try:  # Streamlit secrets → environment (Cloud Run uses plain env vars)
    for _k in ("GEMINI_API_KEY", "GEMINI_MODEL"):
        if _k in st.secrets and not os.environ.get(_k):
            os.environ[_k] = st.secrets[_k]
except Exception:  # no secrets.toml is the normal state
    logging.getLogger("nyaya").debug("no Streamlit secrets file; using environment only")

ss = st.session_state
ss.setdefault("judge_items", [])
ss.setdefault("attacks", [])


@st.cache_data(ttl=3600, show_spinner=False)
def get_prices(tickers: tuple[str, ...]) -> tuple[dict, str]:
    """End-of-day prices, cached for an hour."""
    return load_prices(list(tickers))


@st.cache_data(ttl=1800, show_spinner=False)
def get_news(tickers: tuple[str, ...]) -> list[FeedItem]:
    """Headlines for all tickers (fetched in parallel), cached for 30 minutes."""
    return load_news_many(list(tickers), 5)


@st.cache_data(ttl=600, show_spinner=False, max_entries=64)
def desk(tickers: tuple[str, ...], extra: tuple[FeedItem, ...], horizon: int) -> tuple[DeskResult, dict, str]:
    """One full desk run, memoised on (watchlist, extra items, horizon)."""
    prices, note = get_prices(tickers)
    return run_desk(list(tickers), prices, get_news(tickers), extra_items=list(extra), horizon=horizon, note=note), prices, note


# ----------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("### Desk settings")
    tickers = st.multiselect("Watchlist (NSE)", list(UNIVERSE), default=list(UNIVERSE),
                             format_func=lambda t: f"{name_of(t)} ({t.replace('.NS', '')})",
                             help="Stocks the desk will research.")
    horizon = st.select_slider("Forecast horizon (trading days)", [1, 3, 5, 10, 20], value=5,
                               help="The judge forecasts the chance the close after this many days beats the last close.")
    st.markdown("**Risk rules**")
    rules = RiskRules(
        max_position=st.slider("Max weight per stock", 0.02, 0.25, 0.10, 0.01, format="%.2f",
                               help="Hard cap on any single position, as a fraction of capital."),
        max_sector=st.slider("Max weight per sector", 0.05, 0.50, 0.25, 0.01, format="%.2f",
                             help="Hard cap on total exposure to one sector."),
        drawdown_kill=st.slider("Drawdown kill-switch", 0.02, 0.20, 0.08, 0.01, format="%.2f",
                                help="If the book is down this much, no new positions are opened."),
    )
    drawdown = st.slider("Simulate current book drawdown", -0.20, 0.0, 0.0, 0.01, format="%.2f",
                         help="Drag below the kill-switch to watch the desk stop trading.")
    st.markdown("**Accessibility**")
    lang = st.radio("Explanation language", ["English", "हिन्दी (Hindi)"], horizontal=True)
    high_contrast = st.toggle("High-contrast mode", help="Pure white background, thicker borders, underlined links.")
    st.caption(("Gemini narrator: on." if llm_available() else
                "Gemini narrator: off (template mode). Set GEMINI_API_KEY to enable.") +
               " Numbers never come from the LLM.")

theme.inject(high_contrast)
ui.nav()

if not tickers:
    st.warning("Pick at least one stock in the sidebar to start.")
    st.stop()

with st.spinner("Collecting evidence, screening it, holding trials…"):
    result, prices, note = desk(tuple(tickers), tuple(ss.judge_items + ss.attacks), horizon)

verdicts = result.verdicts
buys = sum(v.action == "BUY" for v in verdicts.values())
ui.hero({"Stocks on trial": str(len(verdicts)), "Items screened": str(len(result.feed)),
         "Quarantined": str(sum(i.verdict == "quarantined" for i in result.feed)), "BUY calls": str(buys)}, note)

ctx = views.Context(
    tickers=tickers, horizon=horizon, verdicts=verdicts, feed=result.feed, prices=prices, rules=rules,
    drawdown=drawdown, hindi=lang.startswith("हि"),
    rerun_desk=lambda extra: desk(tuple(tickers), extra, horizon)[0].verdicts)

tabs = st.tabs(["Verdicts & Portfolio", "Courtroom", "Evidence Locker", "Attack Lab", "Add feed item", "Audit",
                "How it works"])
renderers = [views.render_verdicts, views.render_courtroom, views.render_evidence, views.render_attack_lab,
             views.render_add_item, views.render_audit, views.render_how]
for tab, render in zip(tabs, renderers, strict=True):
    with tab:
        render(ctx)
