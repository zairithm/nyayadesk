"""NyayaDesk: the Market Courtroom. Streamlit entry point.

This file only wires things together: sidebar settings → cached data → pipeline → views.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

import pandas as pd
import streamlit as st

from nyaya.explain import llm_available
from nyaya.market import UNIVERSE, load_news_many, load_prices, name_of
from nyaya.models import QUARANTINED, Action, FeedItem, Verdict
from nyaya.pipeline import DeskResult, run_desk
from nyaya.portfolio import RiskRules
from ui import components as ui
from ui import theme, views

log = logging.getLogger("nyaya")
HORIZONS = [1, 3, 5, 10, 20]
SECRET_KEYS = ("GEMINI_API_KEY", "GEMINI_MODEL")
TABS = {
    "Verdicts & Portfolio": views.render_verdicts,
    "Courtroom": views.render_courtroom,
    "Evidence Locker": views.render_evidence,
    "Attack Lab": views.render_attack_lab,
    "Add feed item": views.render_add_item,
    "Audit": views.render_audit,
    "How it works": views.render_how,
}


@dataclass
class Settings:
    """Everything the user chose in the sidebar."""

    tickers: list[str]
    horizon: int
    rules: RiskRules
    drawdown: float
    hindi: bool
    high_contrast: bool


def load_secrets() -> None:
    """Copy Streamlit secrets into the environment (Cloud Run uses plain env vars)."""
    try:
        for key in SECRET_KEYS:
            if key in st.secrets and not os.environ.get(key):
                os.environ[key] = st.secrets[key]
    except Exception:  # noqa: BLE001 - no secrets.toml is the normal state
        log.debug("no Streamlit secrets file; using environment only")


@st.cache_data(ttl=3600, show_spinner=False)
def get_prices(tickers: tuple[str, ...]) -> tuple[dict[str, pd.DataFrame], str]:
    """End-of-day prices, cached for an hour."""
    return load_prices(list(tickers))


@st.cache_data(ttl=1800, show_spinner=False)
def get_news(tickers: tuple[str, ...]) -> list[FeedItem]:
    """Headlines for all tickers (fetched in parallel), cached for 30 minutes."""
    return load_news_many(list(tickers), 5)


@st.cache_data(ttl=600, show_spinner=False, max_entries=64)
def desk(tickers: tuple[str, ...], extra: tuple[FeedItem, ...], horizon: int
         ) -> tuple[DeskResult, dict[str, pd.DataFrame], str]:
    """One full desk run, memoised on (watchlist, extra items, horizon)."""
    prices, note = get_prices(tickers)
    result = run_desk(list(tickers), prices, get_news(tickers), extra_items=list(extra), horizon=horizon, note=note)
    return result, prices, note


def _risk_rules() -> RiskRules:
    """Risk sliders; every limit is a hard cap the desk cannot break."""
    st.markdown("**Risk rules**")
    return RiskRules(
        max_position=st.slider("Max weight per stock", 0.02, 0.25, 0.10, 0.01, format="%.2f",
                               help="Hard cap on any single position, as a fraction of capital."),
        max_sector=st.slider("Max weight per sector", 0.05, 0.50, 0.25, 0.01, format="%.2f",
                             help="Hard cap on total exposure to one sector."),
        drawdown_kill=st.slider("Drawdown kill-switch", 0.02, 0.20, 0.08, 0.01, format="%.2f",
                                help="If the book is down this much, no new positions are opened."),
    )


def sidebar() -> Settings:
    """Render the sidebar and return the chosen settings."""
    with st.sidebar:
        st.markdown("### Desk settings")
        tickers = st.multiselect("Watchlist (NSE)", list(UNIVERSE), default=list(UNIVERSE),
                                 format_func=lambda t: f"{name_of(t)} ({t.replace('.NS', '')})",
                                 help="Stocks the desk will research.")
        horizon = st.select_slider("Forecast horizon (trading days)", HORIZONS, value=5,
                                   help="The judge forecasts the chance the close after this many days "
                                        "beats the last close.")
        rules = _risk_rules()
        drawdown = st.slider("Simulate current book drawdown", -0.20, 0.0, 0.0, 0.01, format="%.2f",
                             help="Drag below the kill-switch to watch the desk stop trading.")
        st.markdown("**Accessibility**")
        lang = st.radio("Explanation language", ["English", "हिन्दी (Hindi)"], horizontal=True)
        high_contrast = st.toggle("High-contrast mode",
                                  help="Pure white background, thicker borders, underlined links.")
        narrator = ("Gemini narrator: on." if llm_available() else
                    "Gemini narrator: off (template mode). Set GEMINI_API_KEY to enable.")
        st.caption(narrator + " Numbers never come from the LLM.")
    return Settings(tickers, horizon, rules, drawdown, lang.startswith("हि"), high_contrast)


def _hero(verdicts: dict[str, Verdict], feed: list[FeedItem], note: str) -> None:
    """Headline counters shown above the tabs."""
    ui.hero({"Stocks on trial": str(len(verdicts)), "Items screened": str(len(feed)),
             "Quarantined": str(sum(i.verdict == QUARANTINED for i in feed)),
             "BUY calls": str(sum(v.action == Action.BUY for v in verdicts.values()))}, note)


def main() -> None:
    """Build the page: settings → desk run → hero → tabs."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    st.set_page_config(page_title="NyayaDesk · Every headline, on trial", page_icon="⚖️", layout="wide")
    load_secrets()
    ss = st.session_state
    ss.setdefault("judge_items", [])
    ss.setdefault("attacks", [])

    cfg = sidebar()
    theme.inject(high_contrast=cfg.high_contrast)
    ui.nav()
    if not cfg.tickers:
        st.warning("Pick at least one stock in the sidebar to start.")
        st.stop()

    watchlist = tuple(cfg.tickers)
    with st.spinner("Collecting evidence, screening it, holding trials…"):
        result, prices, note = desk(watchlist, tuple(ss.judge_items + ss.attacks), cfg.horizon)
    _hero(result.verdicts, result.feed, note)

    ctx = views.Context(
        tickers=cfg.tickers, horizon=cfg.horizon, verdicts=result.verdicts, feed=result.feed, prices=prices,
        rules=cfg.rules, drawdown=cfg.drawdown, hindi=cfg.hindi,
        rerun_desk=lambda extra: desk(watchlist, extra, cfg.horizon)[0].verdicts)
    for tab, render in zip(st.tabs(list(TABS)), TABS.values(), strict=True):
        with tab:
            render(ctx)


main()
