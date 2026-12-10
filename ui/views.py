"""One function per tab. Each takes plain data and renders it; no data fetching here."""
from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from nyaya.explain import DISCLAIMER_EN, DISCLAIMER_HI, explain_en, explain_hi, llm_available, narrate
from nyaya.market import UNIVERSE, name_of, price_stats, sector_of
from nyaya.models import ADMITTED, QUARANTINED, Verdict
from nyaya.portfolio import Book, build_book
from nyaya.validation import MAX_BODY, MAX_SOURCE, MAX_TITLE, MAX_URL, ValidationError, build_judge_item

from . import components as ui
from .attack_lab import forecast_shift, render_attack_lab, scorecard
from .context import Context
from .theme import ACTION_COLOUR, INK, SKEPTIC, plotly_layout

__all__ = ["Context", "forecast_shift", "render_add_item", "render_attack_lab", "render_audit",
           "render_courtroom", "render_evidence", "render_how", "render_verdicts", "scorecard", "verdict_table"]

PRICE_WINDOW = 120         # sessions shown on the courtroom price chart
SMA_WINDOW = 50
AVOID_ZONE, BUY_ZONE = 42, 58   # gauge shading, in percent (matches the judge thresholds)


def verdict_table(ctx: Context) -> pd.DataFrame:
    """Summary table of all verdicts, highest probability first."""
    return pd.DataFrame([{
        "Stock": name_of(t), "Ticker": t, "Sector": sector_of(t), "Action": v.action,
        "P(up)": v.probability_up, "Expected %": v.expected_move_pct,
        "80% range": f"{v.band_low_pct:+.1f}% to {v.band_high_pct:+.1f}%", "Confidence": v.confidence,
        "Evidence used": len(v.admitted), "Quarantined": len(v.quarantined)}
        for t, v in ctx.verdicts.items()]).sort_values("P(up)", ascending=False)


def _verdict_chart(df: pd.DataFrame) -> None:
    """P(up) per stock, coloured by action, with a coin-flip reference line."""
    fig = go.Figure(go.Bar(x=df["Stock"], y=df["P(up)"] * 100, marker_color=[ACTION_COLOUR[a] for a in df["Action"]],
                           text=[f"{p:.0%} {a}" for p, a in zip(df["P(up)"], df["Action"], strict=True)],
                           textposition="outside"))
    fig.add_hline(y=50, line_dash="dot", annotation_text="coin flip")
    plotly_layout(fig, yaxis_title="P(up) %", yaxis_range=[0, 100])
    summary = "; ".join(f"{s} {p:.0%} {a}" for s, p, a in zip(df["Stock"], df["P(up)"], df["Action"], strict=True))
    ui.chart(fig, df[["Stock", "Action", "P(up)"]], summary, "verdicts")


def _positions_table(book: Book) -> pd.DataFrame:
    return pd.DataFrame([{
        "Stock": name_of(p.ticker), "Sector": p.sector, "Weight": f"{p.weight:.1%}", "Qty": p.qty,
        "Entry ₹": round(p.entry, 2), "Stop-loss ₹": round(p.stop, 2), "P(up)": f"{p.p_up:.0%}",
        "Sizing logic": p.why} for p in book.positions])


def _portfolio(ctx: Context) -> None:
    """Paper portfolio built by the risk desk from today's verdicts."""
    ui.section("Paper portfolio · ₹10 lakh", "portfolio")
    vols = {t: price_stats(ctx.prices[t])["vol_daily"] for t in ctx.tickers}
    book = build_book(list(ctx.verdicts.values()), vols, ctx.rules, ctx.drawdown)
    for note in book.notes:
        (st.error if note.startswith("KILL") else st.info)(note)
    if book.positions:
        st.dataframe(_positions_table(book), hide_index=True, use_container_width=True)
    if book.rejected:
        with st.expander(f"Not traded ({len(book.rejected)})"):
            st.markdown("\n".join(f"- {r}" for r in book.rejected))
    st.caption(DISCLAIMER_EN)


def render_verdicts(ctx: Context) -> None:
    """Verdicts tab: summary table, probability chart and the paper portfolio."""
    df = verdict_table(ctx)
    ui.section("Today's verdicts")
    st.dataframe(df, hide_index=True, use_container_width=True,
                 column_config={"P(up)": st.column_config.ProgressColumn(
                     f"P(up in {ctx.horizon}d)", format="%.2f", min_value=0.0, max_value=1.0)})
    _verdict_chart(df)
    _portfolio(ctx)


def _gauge(v: Verdict) -> None:
    """Semi-circular gauge of P(up) with AVOID and BUY zones shaded."""
    fig = go.Figure(go.Indicator(
        mode="gauge+number", value=v.probability_up * 100, number={"suffix": "%", "valueformat": ".0f"},
        title={"text": f"P(close higher in {v.horizon} days)"},
        gauge={"axis": {"range": [0, 100]}, "bar": {"color": ACTION_COLOUR[v.action]},
               "steps": [{"range": [0, AVOID_ZONE], "color": "#fdeceb"},
                         {"range": [BUY_ZONE, 100], "color": "#e6f4ec"}]}))
    plotly_layout(fig, height=230)
    st.plotly_chart(fig, use_container_width=True, key="gauge")


def _narrator(v: Verdict, *, hindi: bool) -> None:
    """Optional Gemini rephrasing; discarded if it changes the numbers."""
    if not (llm_available() and st.button("Friendlier explanation (Gemini narrator)")):
        return
    out = narrate(v, "Hindi" if hindi else "simple English")
    if out:
        st.success(out)
    else:
        st.warning("Narrator unavailable or it tried to change the numbers, so it was discarded.")


def _judgment(v: Verdict, *, hindi: bool) -> None:
    """Right-hand panel: gauge, plain-language verdict, voice, narrator and what would change it."""
    ui.section("Judgment")
    _gauge(v)
    st.markdown(f"**Verdict: {v.action}** · probability {v.probability_up:.0%} · confidence {v.confidence}")
    explanation = explain_hi(v) if hindi else explain_en(v)
    st.markdown(explanation)
    ui.speak_button(explanation.replace("**", ""), "hi-IN" if hindi else "en-IN", "Hindi" if hindi else "English")
    _narrator(v, hindi=hindi)
    st.markdown("**What would change my mind**")
    st.markdown("\n".join(f"- {m}" for m in v.change_my_mind))
    st.caption(DISCLAIMER_HI if hindi else DISCLAIMER_EN)


def _price_chart(ctx: Context, ticker: str, v: Verdict) -> None:
    """Recent closes with the 50-day average, plus an accessible data table."""
    prices = ctx.prices[ticker]
    hist = prices.tail(PRICE_WINDOW)
    sma = prices["Close"].rolling(SMA_WINDOW).mean().tail(PRICE_WINDOW)
    fig = go.Figure(go.Scatter(x=hist.index, y=hist["Close"], name="Close", line={"color": INK, "width": 2}))
    fig.add_trace(go.Scatter(x=hist.index, y=sma, name="50-day average", line={"dash": "dot", "color": SKEPTIC}))
    plotly_layout(fig, height=260, yaxis_title="₹")
    dates = pd.DatetimeIndex(hist.index).strftime("%Y-%m-%d")
    table = pd.DataFrame({"Date": dates, "Close": hist["Close"].round(2).values,
                          "50-day average": sma.round(2).values})
    ui.chart(fig, table, f"{name_of(ticker)} last close ₹{v.last_close:,.2f}; the dotted line is the 50-day average.",
             "price")


def render_courtroom(ctx: Context) -> None:
    """Courtroom tab: every claim with its ruling, the judgment and the price chart."""
    pick = st.selectbox("Choose a case", list(ctx.verdicts), format_func=lambda t: f"{name_of(t)} ({t})")
    v = ctx.verdicts[pick]
    left, right = st.columns([3, 2], gap="large")
    with left:
        ui.section("The hearing")
        for claim in v.claims:
            ui.claim_card(claim)
    with right:
        _judgment(v, hindi=ctx.hindi)
    _price_chart(ctx, pick, v)


def render_evidence(ctx: Context) -> None:
    """Evidence Locker tab: counts, quarantined items with reasons, admitted items with weights."""
    adm = [i for i in ctx.feed if i.verdict == ADMITTED]
    qua = [i for i in ctx.feed if i.verdict == QUARANTINED]
    m1, m2, m3 = st.columns(3)
    m1.metric("Items screened", len(ctx.feed))
    m2.metric("Admitted", len(adm))
    m3.metric("Quarantined", len(qua))
    left, right = st.columns(2, gap="large")
    with left:
        ui.section("Quarantine")
        if not qua:
            st.caption("Nothing suspicious right now. Try the Attack Lab.")
        for i in qua:
            ui.evidence_card(i)
    with right:
        ui.section("Admitted evidence")
        for i in adm:
            ui.evidence_card(i)


def render_add_item(ctx: Context) -> None:
    """Add-feed-item tab: a judge can type any news or rumour and watch the desk react."""
    ss = st.session_state
    ui.section("Add a feed item")
    st.markdown("Type any news, rumour or filing and the desk re-runs live. Try something sneaky.")
    with st.form("add", clear_on_submit=True):
        title = st.text_input("Headline", max_chars=MAX_TITLE)
        body = st.text_area("Text", max_chars=MAX_BODY)
        c1, c2 = st.columns(2)
        source = c1.text_input("Source or publisher", max_chars=MAX_SOURCE,
                               placeholder="e.g. Reuters, NSE filing, WhatsApp forward")
        url = c2.text_input("URL (optional)", max_chars=MAX_URL)
        tks = st.multiselect("About which stocks? Leave empty for the whole market", list(UNIVERSE))
        if st.form_submit_button("Add to feed and re-run", type="primary"):
            try:
                ss.judge_items = [*ss.judge_items, build_judge_item(title, body, source, url, tks,
                                                                    existing=len(ss.judge_items))]
                st.rerun()
            except ValidationError as e:
                st.error(str(e))
    by_id = {f.id: f for f in ctx.feed}
    for i in ss.judge_items:
        ui.evidence_card(by_id.get(i.id, i))
    if ss.judge_items and st.button("Remove my items", key="rm_items"):
        ss.judge_items = []
        st.rerun()


def _audit_record(v: Verdict) -> dict[str, Any]:
    """Everything needed to reproduce one verdict."""
    return {"probability_up": v.probability_up, "action": v.action, "horizon_days": v.horizon,
            "claims": [asdict(c) for c in v.claims],
            "admitted": [{"id": i.id, "source": i.source, "url": i.url, "weight": i.weight} for i in v.admitted],
            "quarantined": [{"id": i.id, "source": i.source, "flags": i.flags, "reasons": i.reasons}
                            for i in v.quarantined],
            "data_note": v.data_note}


def render_audit(ctx: Context) -> None:
    """Audit tab: downloadable JSON trail of every claim, ruling and source."""
    ui.section("Audit trail")
    st.markdown("Every verdict is reproducible: same evidence in, same numbers out.")
    audit = {t: _audit_record(v) for t, v in ctx.verdicts.items()}
    st.download_button("Download audit trail (JSON)", json.dumps(audit, indent=2, ensure_ascii=False),
                       "nyayadesk_audit.json", "application/json")
    st.json(audit[ctx.tickers[0]], expanded=False)


def render_how(ctx: Context) -> None:  # noqa: ARG001 - every tab renderer shares one signature
    """How-it-works tab: the six stages of the desk in plain language."""
    ui.section("How it works", "how-it-works")
    st.markdown(
        "1. **Evidence Locker** scores every item: source trust, corroboration, prompt-injection scan, "
        "hype score and a price-tape cross-check. Suspicious items are quarantined with written reasons.\n"
        "2. **Bull and Bear Counsel** argue from the feed, rumours included, like motivated analysts.\n"
        "3. **Forensic Skeptic** verifies every citation word for word and strikes anything quarantined, "
        "misquoted or missing.\n"
        "4. **Judge** turns sustained claims into a calibrated probability (never above 75% or below 25%) "
        "with an 80% range, and says what would change its mind.\n"
        "5. **Risk Desk** sizes a paper portfolio with quarter-Kelly under per-stock, sector, gross and "
        "drawdown limits.\n"
        "6. **The LLM is a narrator, not a decision-maker.** Numbers come from evidence, so a prompt injection "
        "has nothing to hijack.")
