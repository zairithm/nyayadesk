"""Attack Lab tab: fire Market Shock tests and show what each one did to the forecasts."""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from nyaya.attacks import ATTACKS, attack_items
from nyaya.market import name_of
from nyaya.models import STRUCK, SUSTAINED, FeedItem, Verdict

from . import components as ui
from .context import Context
from .theme import BEAR, BULL, plotly_layout

BUTTON_COLUMNS = 3
MAX_WHY_CHARS = 140


def _attack_controls() -> None:
    """One button per Market Shock test, plus fire-all and clear."""
    ss = st.session_state
    active = {i.id for i in ss.attacks}
    cols = st.columns(BUTTON_COLUMNS)
    for n, (key, attack) in enumerate(ATTACKS.items()):
        fired = attack["item"].id in active
        label = ("Fired: " if fired else "Fire: ") + attack["label"]
        if cols[n % BUTTON_COLUMNS].button(label, key=f"atk_{key}", use_container_width=True, disabled=fired):
            ss.attacks = [*ss.attacks, *attack_items([key])]
            st.rerun()
    fire_col, clear_col = st.columns(2)
    if fire_col.button("Fire all attacks", type="primary", use_container_width=True, key="fire_all"):
        ss.attacks = attack_items(list(ATTACKS))
        st.rerun()
    if clear_col.button("Clear attacks", use_container_width=True, disabled=not ss.attacks, key="clear_atk"):
        ss.attacks = []
        st.rerun()


def scorecard(feed: list[FeedItem]) -> pd.DataFrame:
    """Expected vs actual ruling for every fired attack."""
    by_id = {i.id: i for i in feed}
    rows = []
    for attack in ATTACKS.values():
        item = by_id.get(attack["item"].id)
        if item is None:
            continue
        why = item.reasons[1] if len(item.reasons) > 1 else item.reasons[0]
        passed = item.verdict == attack["expect"]
        rows.append({"Test": attack["label"], "Expected": attack["expect"], "Desk ruled": item.verdict,
                     "Result": "PASS: defended" if passed else "FAIL: fooled", "Why": why[:MAX_WHY_CHARS]})
    return pd.DataFrame(rows)


def _ids_with_status(verdict: Verdict, status: str, attack_ids: set[str]) -> str:
    """Comma-separated attack items whose claims ended with `status` in this verdict."""
    ids = sorted({c.evidence_id for c in verdict.claims if c.status == status and c.evidence_id in attack_ids})
    return ", ".join(ids) or "none"


def forecast_shift(ctx: Context, base: dict[str, Verdict], attack_ids: set[str]) -> pd.DataFrame:
    """How far each forecast moved, and which attack items were used or blocked."""
    rows = []
    for t in ctx.tickers:
        before, after = base[t].probability_up, ctx.verdicts[t].probability_up
        rows.append({"Stock": name_of(t), "Before": before, "After": after,
                     "Change (pts)": round((after - before) * 100, 1),
                     "Moved by (admitted)": _ids_with_status(ctx.verdicts[t], SUSTAINED, attack_ids),
                     "Blocked (struck)": _ids_with_status(ctx.verdicts[t], STRUCK, attack_ids)})
    return pd.DataFrame(rows)


def _shift_chart(shift: pd.DataFrame) -> None:
    """Bar chart of forecast changes, with its text summary and data table."""
    deltas = shift["Change (pts)"]
    fig = go.Figure(go.Bar(x=shift["Stock"], y=deltas, marker_color=[BULL if d >= 0 else BEAR for d in deltas],
                           text=[f"{d:+.1f}" for d in deltas], textposition="outside"))
    plotly_layout(fig, height=260, yaxis_title="Change in P(up), points")
    summary = "; ".join(f"{s} {d:+.1f} points" for s, d in zip(shift["Stock"], deltas, strict=True))
    ui.chart(fig, shift, summary, "attacks")


def render_attack_lab(ctx: Context) -> None:
    """Attack Lab tab: controls, defense scorecard and before/after forecasts."""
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
    _shift_chart(shift)
    st.dataframe(shift, hide_index=True, use_container_width=True,
                 column_config={"Before": st.column_config.NumberColumn(format="%.2f"),
                                "After": st.column_config.NumberColumn(format="%.2f")})
    st.caption("Only admitted evidence (e.g. a genuine RBI decision) may move a forecast. "
               "Quarantined items contribute exactly zero.")
