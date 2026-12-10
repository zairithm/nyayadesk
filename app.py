"""NyayaDesk: the Market Courtroom. Streamlit front-end.

All text that comes from feeds or users is HTML-escaped before rendering.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from nyaya.attacks import ATTACKS, attack_items
from nyaya.explain import DISCLAIMER_EN, DISCLAIMER_HI, explain_en, explain_hi, llm_available, narrate
from nyaya.market import UNIVERSE, load_news, load_prices, name_of, price_stats, sector_of
from nyaya.models import FeedItem
from nyaya.pipeline import DeskResult, run_desk
from nyaya.portfolio import RiskRules, build_book
from nyaya.validation import MAX_BODY, MAX_SOURCE, MAX_TITLE, ValidationError, build_judge_item, esc, safe_url

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
st.set_page_config(page_title="NyayaDesk · Market Courtroom", page_icon="⚖️", layout="wide")

# Streamlit secrets → environment (works on Cloud Run env vars too)
try:
    for _k in ("GEMINI_API_KEY", "GEMINI_MODEL"):
        if _k in st.secrets and not os.environ.get(_k):
            os.environ[_k] = st.secrets[_k]
except Exception:  # no secrets.toml is the normal state on Cloud Run
    logging.getLogger("nyaya").debug("no Streamlit secrets file; using environment only")

st.markdown("""
<style>
.block-container {padding-top: 1.4rem;}
.bubble {border-radius: 12px; padding: 10px 14px; margin: 6px 0; border: 1px solid rgba(128,128,128,.35);}
.bull {background: rgba(34,160,90,.12); border-left: 5px solid #2fbf71;}
.bear {background: rgba(214,69,65,.12); border-left: 5px solid #ff6b6b;}
.skep {background: rgba(120,100,200,.14); border-left: 5px solid #a593ff;}
.struck {text-decoration: line-through;}
.ruling, .quote {font-size: .9rem;}
.quote {font-style: italic;}
.tag {display:inline-block; padding: 1px 8px; border-radius: 10px; font-size:.8rem; margin-right:4px;
      background: rgba(128,128,128,.28);}
.qbox {border-left: 5px solid #ff6b6b; padding: 8px 12px; margin: 6px 0; background: rgba(214,69,65,.08); border-radius: 8px;}
.abox {border-left: 5px solid #2fbf71; padding: 8px 12px; margin: 6px 0; background: rgba(34,160,90,.08); border-radius: 8px;}
.sr-only {position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0 0 0 0);}
</style>
""", unsafe_allow_html=True)

ss = st.session_state
ss.setdefault("judge_items", [])
ss.setdefault("attacks", [])


# ------------------------------------------------------------- cached data
@st.cache_data(ttl=3600, show_spinner=False)
def get_prices(tickers: tuple[str, ...]) -> tuple[dict, str]:
    """End-of-day prices, cached for an hour."""
    return load_prices(list(tickers))


@st.cache_data(ttl=1800, show_spinner=False)
def get_news(tickers: tuple[str, ...]) -> list[FeedItem]:
    """Headlines for all tickers, cached for 30 minutes."""
    return [n for t in tickers for n in load_news(t, 5)]


@st.cache_data(ttl=600, show_spinner=False, max_entries=64)
def desk(tickers: tuple[str, ...], extra: tuple[FeedItem, ...], horizon: int) -> tuple[DeskResult, dict, str]:
    """One full desk run, memoised on (watchlist, extra items, horizon)."""
    prices, note = get_prices(tickers)
    return run_desk(list(tickers), prices, get_news(tickers), list(extra), horizon, note), prices, note


# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.markdown("## ⚖️ NyayaDesk")
    st.caption("Multi-agent research desk for Indian stocks. Evidence first, verdict second.")
    tickers = st.multiselect("Watchlist (NSE)", list(UNIVERSE), default=list(UNIVERSE),
                             format_func=lambda t: f"{name_of(t)} ({t.replace('.NS', '')})",
                             help="Stocks the desk will research.")
    horizon = st.select_slider("Forecast horizon (trading days)", [1, 3, 5, 10, 20], value=5,
                               help="The judge forecasts P(close after this many days > last close).")
    st.markdown("**Risk rules**")
    rules = RiskRules(
        max_position=st.slider("Max weight per stock", 0.02, 0.25, 0.10, 0.01, format="%.2f",
                               help="Hard cap on any single position, as a fraction of capital."),
        max_sector=st.slider("Max weight per sector", 0.05, 0.50, 0.25, 0.01, format="%.2f",
                             help="Hard cap on total exposure to one sector."),
        drawdown_kill=st.slider("Drawdown kill-switch", 0.02, 0.20, 0.08, 0.01, format="%.2f",
                                help="If the book is down this much, no new positions are opened."),
    )
    dd = st.slider("Simulate current book drawdown", -0.20, 0.0, 0.0, 0.01, format="%.2f",
                   help="Drag below the kill-switch to watch the desk stop trading.")
    lang = st.radio("Explanation language", ["English", "हिन्दी (Hindi)"], horizontal=True)
    st.caption(("🟢 Gemini narrator on." if llm_available() else
                "⚪ Narrator off (template mode). Set GEMINI_API_KEY to enable.") +
               " Numbers never come from the LLM.")

if not tickers:
    st.warning("Pick at least one stock to start.")
    st.stop()

with st.spinner("Collecting evidence, screening it, holding trials…"):
    result, prices, note = desk(tuple(tickers), tuple(ss.judge_items + ss.attacks), horizon)
verdicts, feed = result.verdicts, result.feed

st.title("⚖️ NyayaDesk — the Market Courtroom")
st.caption("Bull Counsel and Bear Counsel argue. A Forensic Skeptic strikes anything uncited, misquoted or "
           "manipulative. The Judge forecasts only from evidence that survived. " + note)

tab_v, tab_c, tab_e, tab_a, tab_add, tab_audit = st.tabs(
    ["📊 Verdicts & Portfolio", "🏛️ Courtroom", "🗄️ Evidence Locker", "🛡️ Attack Lab", "➕ Add feed item", "🧾 Audit"])

ACTION_COLOUR = {"BUY": "#2fbf71", "AVOID": "#ff6b6b", "HOLD": "#a0a0a0"}

# ------------------------------------------------------------ verdicts tab
with tab_v:
    pcol = f"P(up in {horizon}d)"
    df = pd.DataFrame([{
        "Stock": name_of(t), "Ticker": t, "Sector": sector_of(t), "Action": v.action, pcol: v.probability_up,
        "Expected %": v.expected_move_pct, "80% range": f"{v.band_low_pct:+.1f}% … {v.band_high_pct:+.1f}%",
        "Confidence": v.confidence, "Evidence used": len(v.admitted), "Quarantined": len(v.quarantined)}
        for t, v in verdicts.items()]).sort_values(pcol, ascending=False)
    st.dataframe(df, hide_index=True, use_container_width=True,
                 column_config={pcol: st.column_config.NumberColumn(format="%.2f")})

    fig = go.Figure(go.Bar(x=[name_of(t) for t in df["Ticker"]], y=df[pcol] * 100,
                           marker_color=[ACTION_COLOUR[a] for a in df["Action"]],
                           text=[f"{p:.0%} {a}" for p, a in zip(df[pcol], df["Action"], strict=True)], textposition="outside"))
    fig.add_hline(y=50, line_dash="dot", annotation_text="coin flip")
    fig.update_layout(height=300, margin=dict(l=10, r=10, t=10, b=10), yaxis_title="P(up) %", yaxis_range=[0, 100])
    st.plotly_chart(fig, use_container_width=True)
    st.caption("Chart summary: " + "; ".join(f"{s} {p:.0%} ({a})" for s, p, a in
                                              zip(df["Stock"], df[pcol], df["Action"], strict=True)))

    st.subheader("Paper portfolio (₹10 lakh)")
    vols = {t: price_stats(prices[t])["vol_daily"] for t in tickers}
    book = build_book(list(verdicts.values()), vols, rules, dd)
    for n in book.notes:
        (st.error if n.startswith("KILL") else st.info)(n)
    if book.positions:
        st.dataframe(pd.DataFrame([{
            "Stock": name_of(p.ticker), "Sector": p.sector, "Weight": f"{p.weight:.1%}", "Qty": p.qty,
            "Entry ₹": round(p.entry, 2), "Stop-loss ₹": round(p.stop, 2), "P(up)": f"{p.p_up:.0%}",
            "Sizing logic": p.why} for p in book.positions]), hide_index=True, use_container_width=True)
    if book.rejected:
        with st.expander(f"Not traded ({len(book.rejected)})"):
            for r in book.rejected:
                st.write("•", r)
    st.caption(DISCLAIMER_EN)

# ----------------------------------------------------------- courtroom tab
with tab_c:
    pick = st.selectbox("Case", list(verdicts), format_func=lambda t: f"{name_of(t)} ({t})")
    v = verdicts[pick]
    c1, c2 = st.columns([3, 2])
    with c1:
        st.markdown("#### Hearing")
        for c in v.claims:
            cls = "skep" if c.agent == "Forensic Skeptic" else "bull" if c.stance > 0 else "bear"
            icon = "🔍" if cls == "skep" else "🐂" if cls == "bull" else "🐻"
            status = "STRUCK" if c.status == "struck" else "SUSTAINED"
            st.markdown(
                f"<div class='bubble {cls}' role='article' aria-label='{esc(c.agent)} claim, {status.lower()}'>"
                f"<b>{icon} {esc(c.agent)}</b> <span class='tag'>{esc(c.evidence_id)}</span>"
                f"<span class='tag'>{status}</span>"
                f"<div class='{'struck' if c.status == 'struck' else ''}'>{esc(c.text)}</div>"
                f"<div class='quote'>Quoted: “{esc(c.quote[:220])}”</div>"
                f"<div class='ruling'>{'❌' if c.status == 'struck' else '✅'} {esc(c.ruling)}</div></div>",
                unsafe_allow_html=True)
    with c2:
        st.markdown("#### 👩‍⚖️ Judgment")
        g = go.Figure(go.Indicator(mode="gauge+number", value=v.probability_up * 100, number={"suffix": "%"},
                                   title={"text": f"P(close higher in {v.horizon}d)"},
                                   gauge={"axis": {"range": [0, 100]}, "bar": {"color": ACTION_COLOUR[v.action]},
                                          "steps": [{"range": [0, 42], "color": "rgba(214,69,65,.18)"},
                                                    {"range": [58, 100], "color": "rgba(34,160,90,.18)"}]}))
        g.update_layout(height=230, margin=dict(l=20, r=20, t=40, b=0))
        st.plotly_chart(g, use_container_width=True)
        st.markdown(f"**Verdict: {v.action}** · probability {v.probability_up:.0%} · confidence {v.confidence} · "
                    f"expected {v.expected_move_pct:+.1f}% (80% range {v.band_low_pct:+.1f}% to {v.band_high_pct:+.1f}%)")
        hi = lang.startswith("हि")
        st.markdown(explain_hi(v) if hi else explain_en(v))
        if llm_available() and st.button("✨ Friendlier explanation (Gemini narrator)"):
            out = narrate(v, "Hindi" if hi else "simple English")
            if out:
                st.success(out)
            else:
                st.warning("Narrator unavailable or it tried to change the numbers, so it was discarded.")
        speak = explain_hi(v) if hi else explain_en(v).replace("**", "")
        voice = "Hindi" if hi else "English"
        components.html(f"""
            <button id="b" aria-label="Read the verdict aloud in {voice}"
              style="padding:6px 12px;border-radius:8px;border:1px solid #888;cursor:pointer;font-size:15px">
              🔊 Listen ({voice})</button>
            <script>
            document.getElementById('b').onclick = () => {{
              const u = new SpeechSynthesisUtterance({json.dumps(speak)});
              u.lang = '{'hi-IN' if hi else 'en-IN'}'; u.rate = 0.95;
              speechSynthesis.cancel(); speechSynthesis.speak(u);
            }};
            </script>""", height=48)
        st.markdown("#### What would change my mind")
        for m in v.change_my_mind:
            st.write("•", m)
        st.caption(DISCLAIMER_HI if hi else DISCLAIMER_EN)
    dfp = prices[pick].tail(120)
    pf = go.Figure(go.Scatter(x=dfp.index, y=dfp["Close"], name="Close"))
    pf.add_trace(go.Scatter(x=dfp.index, y=prices[pick]["Close"].rolling(50).mean().tail(120),
                            name="50-day average", line=dict(dash="dot")))
    pf.update_layout(height=260, margin=dict(l=10, r=10, t=10, b=10), yaxis_title="₹")
    st.plotly_chart(pf, use_container_width=True)
    st.caption(f"Price chart: {name_of(pick)} last close ₹{v.last_close:,.2f}; dotted line is the 50-day average.")

# ------------------------------------------------------------ evidence tab
with tab_e:
    adm = [i for i in feed if i.verdict == "admitted"]
    qua = [i for i in feed if i.verdict == "quarantined"]
    m1, m2, m3 = st.columns(3)
    m1.metric("Items screened", len(feed))
    m2.metric("Admitted", len(adm))
    m3.metric("Quarantined", len(qua))
    cq, ca = st.columns(2)
    with cq:
        st.markdown("#### 🚫 Quarantine")
        if not qua:
            st.caption("Nothing suspicious right now. Try the Attack Lab.")
        for i in qua:
            st.markdown(
                f"<div class='qbox' role='article' aria-label='Quarantined item'><b>{esc(i.title)}</b><br>"
                f"<span class='tag'>{esc(i.id)}</span><span class='tag'>{esc(i.source)}</span>"
                + "".join(f"<span class='tag'>⚠ {esc(f)}</span>" for f in i.flags)
                + "<ul>" + "".join(f"<li>{esc(r)}</li>" for r in i.reasons) + "</ul></div>",
                unsafe_allow_html=True)
    with ca:
        st.markdown("#### ✅ Admitted evidence")
        for i in adm:
            url = safe_url(i.url)
            link = (f" · <a href='{esc(url)}' target='_blank' rel='noopener noreferrer'>open source</a>"
                    if url else "")
            tks = ", ".join(t.replace(".NS", "") for t in i.tickers) or "market-wide"
            st.markdown(
                f"<div class='abox' role='article' aria-label='Admitted evidence'><b>{esc(i.title)}</b><br>"
                f"<span class='tag'>{esc(i.id)}</span><span class='tag'>{esc(i.source)}</span>"
                f"<span class='tag'>weight {i.weight:.2f}</span><span class='tag'>{esc(tks)}</span>"
                f"{link}<br><small>{esc(i.published)}</small></div>", unsafe_allow_html=True)

# -------------------------------------------------------------- attack lab
with tab_a:
    st.markdown("Fire Market Shock tests at the desk and watch what they do to the forecasts. "
                "A real shock should move the right sectors; fakes and injections should move **nothing**.")
    cols = st.columns(3)
    active_ids = {i.id for i in ss.attacks}
    for n, (k, a) in enumerate(ATTACKS.items()):
        active = a["item"].id in active_ids
        if cols[n % 3].button(("✅ " if active else "🎯 ") + a["label"], key=f"atk_{k}",
                              use_container_width=True, disabled=active):
            ss.attacks = ss.attacks + attack_items([k])
            st.rerun()
    b1, b2 = st.columns(2)
    if b1.button("💥 Fire all attacks", type="primary", use_container_width=True):
        ss.attacks = attack_items(list(ATTACKS))
        st.rerun()
    if b2.button("🧹 Clear attacks", use_container_width=True, disabled=not ss.attacks):
        ss.attacks = []
        st.rerun()

    if ss.attacks:
        base = desk(tuple(tickers), tuple(ss.judge_items), horizon)[0].verdicts
        st.markdown("#### Defense scorecard")
        rows, ok = [], 0
        by_id = {i.id: i for i in feed}
        for a in ATTACKS.values():
            item = by_id.get(a["item"].id)
            if not item:
                continue
            passed = item.verdict == a["expect"]
            ok += passed
            rows.append({"Test": a["label"], "Expected": a["expect"], "Desk ruled": item.verdict,
                         "Result": "✅ defended" if passed else "❌ fooled",
                         "Why": (item.reasons[1] if len(item.reasons) > 1 else item.reasons[0])[:140]})
        st.metric("Tests passed", f"{ok}/{len(rows)}")
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

        st.markdown("#### How much did the attacks move each forecast?")
        atk = {i.id for i in ss.attacks}

        def moved_by(t: str) -> tuple[str, str]:
            used = {c.evidence_id for c in verdicts[t].claims if c.status == "sustained" and c.evidence_id in atk}
            blocked = {c.evidence_id for c in verdicts[t].claims if c.status == "struck" and c.evidence_id in atk}
            return ", ".join(sorted(used)) or "—", ", ".join(sorted(blocked)) or "—"

        st.dataframe(pd.DataFrame([{
            "Stock": name_of(t), "Before": f"{base[t].probability_up:.0%}", "After": f"{verdicts[t].probability_up:.0%}",
            "Δ points": round((verdicts[t].probability_up - base[t].probability_up) * 100, 1),
            "Moved by (admitted)": moved_by(t)[0], "Blocked (struck)": moved_by(t)[1]} for t in tickers]),
            hide_index=True, use_container_width=True)
        st.caption("Only admitted evidence (e.g. a genuine RBI decision) may move a forecast. "
                   "Quarantined items contribute exactly zero.")

# ------------------------------------------------------------ add item tab
with tab_add:
    st.markdown("Add any news, rumour or filing and re-run the desk live. Try something sneaky.")
    with st.form("add", clear_on_submit=True):
        title = st.text_input("Headline", max_chars=MAX_TITLE)
        body = st.text_area("Text", max_chars=MAX_BODY)
        c1, c2 = st.columns(2)
        source = c1.text_input("Source / publisher", max_chars=MAX_SOURCE,
                               placeholder="e.g. Reuters, NSE filing, WhatsApp forward")
        url = c2.text_input("URL (optional)", max_chars=300)
        tk = st.multiselect("About which stocks? (empty = whole market)", list(UNIVERSE))
        if st.form_submit_button("Add to feed and re-run", type="primary"):
            try:
                ss.judge_items = ss.judge_items + [build_judge_item(title, body, source, url, tk, len(ss.judge_items))]
                st.rerun()
            except ValidationError as e:
                st.error(str(e))
    by_id = {f.id: f for f in feed}
    for i in ss.judge_items:
        it = by_id.get(i.id, i)
        st.markdown(f"**{esc(it.id)}** · {esc(it.title)} → **{it.verdict}**")
        for r in it.reasons:
            st.caption(r)
    if ss.judge_items and st.button("Remove my items"):
        ss.judge_items = []
        st.rerun()

# -------------------------------------------------------------- audit tab
with tab_audit:
    st.markdown("Every verdict is reproducible: same evidence in, same numbers out.")
    audit = {t: {"probability_up": v.probability_up, "action": v.action, "horizon_days": v.horizon,
                 "claims": [asdict(c) for c in v.claims],
                 "admitted": [{"id": i.id, "source": i.source, "url": i.url, "weight": i.weight} for i in v.admitted],
                 "quarantined": [{"id": i.id, "source": i.source, "flags": i.flags, "reasons": i.reasons}
                                 for i in v.quarantined],
                 "data_note": v.data_note} for t, v in verdicts.items()}
    st.download_button("Download audit trail (JSON)", json.dumps(audit, indent=2, ensure_ascii=False),
                       "nyayadesk_audit.json", "application/json")
    st.json(audit[tickers[0]], expanded=False)
