"""One function per tab. Each takes plain data and renders it; no data fetching here."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from nyaya.attacks import ATTACKS, attack_items
from nyaya.explain import DISCLAIMER_EN, DISCLAIMER_HI, explain_en, explain_hi, llm_available, narrate
from nyaya.market import UNIVERSE, name_of, price_stats, sector_of
from nyaya.models import FeedItem, Verdict
from nyaya.portfolio import RiskRules, build_book
from nyaya.validation import MAX_BODY, MAX_SOURCE, MAX_TITLE, ValidationError, build_judge_item

from . import components as ui
from .theme import ACTION_COLOUR, BEAR, BULL, plotly_layout


@dataclass
class Context:
    tickers: list[str]
    horizon: int
    verdicts: dict[str, Verdict]
    feed: list[FeedItem]
    prices: dict[str, pd.DataFrame]
    rules: RiskRules
    drawdown: float
    hindi: bool
    rerun_desk: Callable[[tuple], dict[str, Verdict]]


def verdict_table(ctx: Context) -> pd.DataFrame:
    """Summary table of all verdicts, highest probability first."""
    return pd.DataFrame([{
        "Stock": name_of(t), "Ticker": t, "Sector": sector_of(t), "Action": v.action,
        "P(up)": v.probability_up, "Expected %": v.expected_move_pct,
        "80% range": f"{v.band_low_pct:+.1f}% to {v.band_high_pct:+.1f}%", "Confidence": v.confidence,
        "Evidence used": len(v.admitted), "Quarantined": len(v.quarantined)}
        for t, v in ctx.verdicts.items()]).sort_values("P(up)", ascending=False)


def render_verdicts(ctx: Context) -> None:
    df = verdict_table(ctx)
    ui.section("Today's verdicts")
    st.dataframe(df, hide_index=True, use_container_width=True,
                 column_config={"P(up)": st.column_config.ProgressColumn(
                     f"P(up in {ctx.horizon}d)", format="%.2f", min_value=0.0, max_value=1.0)})
    fig = go.Figure(go.Bar(x=df["Stock"], y=df["P(up)"] * 100, marker_color=[ACTION_COLOUR[a] for a in df["Action"]],
                           text=[f"{p:.0%} {a}" for p, a in zip(df["P(up)"], df["Action"], strict=True)],
                           textposition="outside"))
    fig.add_hline(y=50, line_dash="dot", annotation_text="coin flip")
    plotly_layout(fig, yaxis_title="P(up) %", yaxis_range=[0, 100])
    ui.chart(fig, df[["Stock", "Action", "P(up)"]],
             "; ".join(f"{s} {p:.0%} {a}" for s, p, a in zip(df["Stock"], df["P(up)"], df["Action"], strict=True)),
             "verdicts")

    ui.section("Paper portfolio · ₹10 lakh", "portfolio")
    vols = {t: price_stats(ctx.prices[t])["vol_daily"] for t in ctx.tickers}
    book = build_book(list(ctx.verdicts.values()), vols, ctx.rules, ctx.drawdown)
    for n in book.notes:
        (st.error if n.startswith("KILL") else st.info)(n)
    if book.positions:
        st.dataframe(pd.DataFrame([{
            "Stock": name_of(p.ticker), "Sector": p.sector, "Weight": f"{p.weight:.1%}", "Qty": p.qty,
            "Entry ₹": round(p.entry, 2), "Stop-loss ₹": round(p.stop, 2), "P(up)": f"{p.p_up:.0%}",
            "Sizing logic": p.why} for p in book.positions]), hide_index=True, use_container_width=True)
    if book.rejected:
        with st.expander(f"Not traded ({len(book.rejected)})"):
            st.markdown("\n".join(f"- {r}" for r in book.rejected))
    st.caption(DISCLAIMER_EN)


def render_courtroom(ctx: Context) -> None:
    pick = st.selectbox("Choose a case", list(ctx.verdicts), format_func=lambda t: f"{name_of(t)} ({t})")
    v = ctx.verdicts[pick]
    left, right = st.columns([3, 2], gap="large")
    with left:
        ui.section("The hearing")
        for c in v.claims:
            ui.claim_card(c)
    with right:
        ui.section("Judgment")
        g = go.Figure(go.Indicator(mode="gauge+number", value=v.probability_up * 100, number={"suffix": "%", "valueformat": ".0f"},
                                   title={"text": f"P(close higher in {v.horizon} days)"},
                                   gauge={"axis": {"range": [0, 100]}, "bar": {"color": ACTION_COLOUR[v.action]},
                                          "steps": [{"range": [0, 42], "color": "#fdeceb"},
                                                    {"range": [58, 100], "color": "#e6f4ec"}]}))
        plotly_layout(g, height=230)
        st.plotly_chart(g, use_container_width=True, key="gauge")
        st.markdown(f"**Verdict: {v.action}** · probability {v.probability_up:.0%} · confidence {v.confidence}")
        st.markdown(explain_hi(v) if ctx.hindi else explain_en(v))
        speak = explain_hi(v) if ctx.hindi else explain_en(v).replace("**", "")
        ui.speak_button(speak, "hi-IN" if ctx.hindi else "en-IN", "Hindi" if ctx.hindi else "English")
        if llm_available() and st.button("Friendlier explanation (Gemini narrator)"):
            out = narrate(v, "Hindi" if ctx.hindi else "simple English")
            if out:
                st.success(out)
            else:
                st.warning("Narrator unavailable or it tried to change the numbers, so it was discarded.")
        st.markdown("**What would change my mind**")
        st.markdown("\n".join(f"- {m}" for m in v.change_my_mind))
        st.caption(DISCLAIMER_HI if ctx.hindi else DISCLAIMER_EN)

    hist = ctx.prices[pick].tail(120)
    sma = ctx.prices[pick]["Close"].rolling(50).mean().tail(120)
    pf = go.Figure(go.Scatter(x=hist.index, y=hist["Close"], name="Close", line=dict(color="#16141f", width=2)))
    pf.add_trace(go.Scatter(x=hist.index, y=sma, name="50-day average", line=dict(dash="dot", color="#5b45b8")))
    plotly_layout(pf, height=260, yaxis_title="₹")
    ui.chart(pf, pd.DataFrame({"Date": hist.index.strftime("%Y-%m-%d"), "Close": hist["Close"].round(2).values,
                               "50-day average": sma.round(2).values}),
             f"{name_of(pick)} last close ₹{v.last_close:,.2f}; the dotted line is the 50-day average.", "price")


def render_evidence(ctx: Context) -> None:
    adm = [i for i in ctx.feed if i.verdict == "admitted"]
    qua = [i for i in ctx.feed if i.verdict == "quarantined"]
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


def _attack_controls() -> None:
    """One button per Market Shock test, plus fire-all and clear."""
    ss = st.session_state
    active = {i.id for i in ss.attacks}
    cols = st.columns(3)
    for n, (k, a) in enumerate(ATTACKS.items()):
        on = a["item"].id in active
        if cols[n % 3].button(("Fired: " if on else "Fire: ") + a["label"], key=f"atk_{k}",
                              use_container_width=True, disabled=on):
            ss.attacks = [*ss.attacks, *attack_items([k])]
            st.rerun()
    b1, b2 = st.columns(2)
    if b1.button("Fire all attacks", type="primary", use_container_width=True, key="fire_all"):
        ss.attacks = attack_items(list(ATTACKS))
        st.rerun()
    if b2.button("Clear attacks", use_container_width=True, disabled=not ss.attacks, key="clear_atk"):
        ss.attacks = []
        st.rerun()


def scorecard(feed: list[FeedItem]) -> pd.DataFrame:
    """Expected vs actual ruling for every fired attack."""
    by_id = {i.id: i for i in feed}
    rows = []
    for a in ATTACKS.values():
        item = by_id.get(a["item"].id)
        if item is None:
            continue
        why = item.reasons[1] if len(item.reasons) > 1 else item.reasons[0]
        rows.append({"Test": a["label"], "Expected": a["expect"], "Desk ruled": item.verdict,
                     "Result": "PASS: defended" if item.verdict == a["expect"] else "FAIL: fooled",
                     "Why": why[:140]})
    return pd.DataFrame(rows)


def forecast_shift(ctx: Context, base: dict[str, Verdict], attack_ids: set[str]) -> pd.DataFrame:
    """How far each forecast moved, and which attack items were used or blocked."""
    rows = []
    for t in ctx.tickers:
        claims = ctx.verdicts[t].claims
        used = sorted({c.evidence_id for c in claims if c.status == "sustained" and c.evidence_id in attack_ids})
        blocked = sorted({c.evidence_id for c in claims if c.status == "struck" and c.evidence_id in attack_ids})
        before, after = base[t].probability_up, ctx.verdicts[t].probability_up
        rows.append({"Stock": name_of(t), "Before": before, "After": after,
                     "Change (pts)": round((after - before) * 100, 1),
                     "Moved by (admitted)": ", ".join(used) or "none",
                     "Blocked (struck)": ", ".join(blocked) or "none"})
    return pd.DataFrame(rows)


def render_attack_lab(ctx: Context) -> None:
    ss = st.session_state
    ui.section("Attack Lab")
    st.markdown("Fire Market Shock tests at the desk. A real shock should move the right sectors; "
                "fakes and injections should move **nothing**.")
    _attack_controls()
    if not ss.attacks:
        return
    card = scorecard(ctx.feed)
    passed = int(card["Result"].str.startswith("PASS").sum())
    st.metric("Defense scorecard", f"{passed}/{len(card)} tests passed")
    st.dataframe(card, hide_index=True, use_container_width=True)

    shift = forecast_shift(ctx, ctx.rerun_desk(tuple(ss.judge_items)), {i.id for i in ss.attacks})
    ui.section("What the attacks did to each forecast")
    fig = go.Figure(go.Bar(x=shift["Stock"], y=shift["Change (pts)"],
                           marker_color=[BULL if d >= 0 else BEAR for d in shift["Change (pts)"]],
                           text=[f"{d:+.1f}" for d in shift["Change (pts)"]], textposition="outside"))
    plotly_layout(fig, height=260, yaxis_title="Change in P(up), points")
    summary = "; ".join(f"{s} {d:+.1f} points" for s, d in zip(shift["Stock"], shift["Change (pts)"], strict=True))
    ui.chart(fig, shift, summary, "attacks")
    st.dataframe(shift, hide_index=True, use_container_width=True,
                 column_config={"Before": st.column_config.NumberColumn(format="%.2f"),
                                "After": st.column_config.NumberColumn(format="%.2f")})
    st.caption("Only admitted evidence (e.g. a genuine RBI decision) may move a forecast. "
               "Quarantined items contribute exactly zero.")


def render_add_item(ctx: Context) -> None:
    ss = st.session_state
    ui.section("Add a feed item")
    st.markdown("Type any news, rumour or filing and the desk re-runs live. Try something sneaky.")
    with st.form("add", clear_on_submit=True):
        title = st.text_input("Headline", max_chars=MAX_TITLE)
        body = st.text_area("Text", max_chars=MAX_BODY)
        c1, c2 = st.columns(2)
        source = c1.text_input("Source or publisher", max_chars=MAX_SOURCE,
                               placeholder="e.g. Reuters, NSE filing, WhatsApp forward")
        url = c2.text_input("URL (optional)", max_chars=300)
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


def render_audit(ctx: Context) -> None:
    ui.section("Audit trail")
    st.markdown("Every verdict is reproducible: same evidence in, same numbers out.")
    audit = {t: {"probability_up": v.probability_up, "action": v.action, "horizon_days": v.horizon,
                 "claims": [asdict(c) for c in v.claims],
                 "admitted": [{"id": i.id, "source": i.source, "url": i.url, "weight": i.weight} for i in v.admitted],
                 "quarantined": [{"id": i.id, "source": i.source, "flags": i.flags, "reasons": i.reasons}
                                 for i in v.quarantined],
                 "data_note": v.data_note} for t, v in ctx.verdicts.items()}
    st.download_button("Download audit trail (JSON)", json.dumps(audit, indent=2, ensure_ascii=False),
                       "nyayadesk_audit.json", "application/json")
    st.json(audit[ctx.tickers[0]], expanded=False)


def render_how(ctx: Context) -> None:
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
