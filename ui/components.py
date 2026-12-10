"""Reusable, accessible UI pieces. Every dynamic string is escaped with `esc`."""
from __future__ import annotations

import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from nyaya.models import Admission, Claim, FeedItem, Ruling
from nyaya.validation import esc, safe_url

AGENT_CLASS = {"Bull Counsel": "nd-bull", "Bear Counsel": "nd-bear", "Forensic Skeptic": "nd-skep"}


def html(markup: str) -> None:
    """Render trusted template markup (callers must escape dynamic values)."""
    st.markdown(markup, unsafe_allow_html=True)


def nav() -> None:
    """Top navigation bar with the brand and a skip link to How it works."""
    html("""
    <nav class="nd-nav" aria-label="Primary">
      <div class="nd-brand"><span class="nd-mark" aria-hidden="true">N</span>NyayaDesk</div>
      <div class="nd-links" aria-hidden="true"><span>Courtroom</span><span>Evidence</span><span>Attack Lab</span>
        <span>Portfolio</span></div>
      <a class="nd-pill" href="#how-it-works">How it works</a>
    </nav>""")


def hero(stats: dict[str, str], note: str) -> None:
    """Landing block: serif headline, plain-language promise, live counters."""
    cells = "".join(f"<div class='nd-stat' role='group' aria-label='{esc(k)}: {esc(v)}'><b>{esc(v)}</b>"
                    f"<span>{esc(k)}</span></div>" for k, v in stats.items())
    html(f"""
    <section class="nd-hero" aria-labelledby="nd-title">
      <h1 id="nd-title" class="nd-h1">Every headline,<br><em>on trial.</em></h1>
      <div>
        <p class="nd-lede">A multi-agent research desk for Indian stocks. Bull and Bear argue, a Forensic Skeptic
        strikes anything uncited, misquoted or manipulative, and the Judge forecasts only from evidence that
        survived.</p>
        <div class="nd-statrow">{cells}</div>
        <p class="nd-fine" style="margin-top:10px">{esc(note)} · Not investment advice.</p>
      </div>
    </section>""")


def section(title: str, anchor: str = "") -> None:
    """Serif section heading, optionally with an anchor id for in-page links."""
    aid = f" id='{esc(anchor)}'" if anchor else ""
    html(f"<h2 class='nd-section'{aid}>{esc(title)}</h2>")


def claim_card(c: Claim) -> None:
    """One courtroom claim with its quoted evidence and the skeptic's ruling."""
    struck = c.status == Ruling.STRUCK
    stance = "bullish" if c.stance > 0 else "bearish" if c.stance < 0 else "neutral"
    html(f"""
    <article class="nd-card {AGENT_CLASS.get(c.agent, '')}"
             aria-label="{esc(c.agent)}, {stance} claim, {'struck' if struck else 'sustained'}">
      <h4>{esc(c.agent)} <span class="nd-tag">{esc(c.evidence_id)}</span>
        <span class="nd-tag {'no' if struck else 'ok'}">{'STRUCK' if struck else 'SUSTAINED'}</span></h4>
      <div class="{'nd-struck' if struck else ''}">{esc(c.text)}</div>
      <div class="nd-quote">Quoted: “{esc(c.quote[:240])}”</div>
      <div class="nd-ruling">Ruling: {esc(c.ruling)}</div>
    </article>""")


def evidence_card(i: FeedItem) -> None:
    """One feed item with source, weight or quarantine flags and the reasons behind them."""
    quarantined = i.verdict == Admission.QUARANTINED
    url = safe_url(i.url)
    link = (f" · <a href='{esc(url)}' target='_blank' rel='noopener noreferrer'>open source "
            f"<span class='sr-only'>(opens in new tab)</span></a>") if url else ""
    tks = ", ".join(t.replace(".NS", "") for t in i.tickers) or "market-wide"
    flags = "".join(f"<span class='nd-tag no'>{esc(f)}</span>" for f in i.flags)
    reasons = "<ul>" + "".join(f"<li>{esc(r)}</li>" for r in i.reasons) + "</ul>" if quarantined else ""
    html(f"""
    <article class="nd-card {'nd-quar' if quarantined else 'nd-adm'}"
             aria-label="{'Quarantined' if quarantined else 'Admitted'} item: {esc(i.title[:80])}">
      <h4>{esc(i.title)}</h4>
      <span class="nd-tag">{esc(i.id)}</span><span class="nd-tag">{esc(i.source)}</span>
      <span class="nd-tag">{'QUARANTINED' if quarantined else f'weight {i.weight:.2f}'}</span>
      <span class="nd-tag">{esc(tks)}</span>{flags}{link}
      {reasons}
    </article>""")


def chart(fig: go.Figure, data: pd.DataFrame, summary: str, key: str) -> None:
    """A chart plus its text summary and an optional data table (screen-reader friendly)."""
    st.plotly_chart(fig, use_container_width=True, key=f"fig_{key}",
                    config={"displaylogo": False, "modeBarButtonsToRemove": ["lasso2d", "select2d"]})
    st.caption(f"Chart summary: {summary}")
    if st.toggle("Show chart data as a table", key=f"tbl_{key}"):
        st.dataframe(data, hide_index=True, use_container_width=True)


def speak_button(text: str, lang_code: str, label: str) -> None:
    """Keyboard-focusable button that reads text aloud with the browser's speech engine."""
    components.html(f"""
      <button id="b" type="button" aria-label="Read the verdict aloud in {esc(label)}"
        style="padding:8px 16px;border-radius:10px;border:0;background:#16141f;color:#fff;
               font:600 14px Inter,system-ui,sans-serif;cursor:pointer">▶ Listen ({esc(label)})</button>
      <script>
      document.getElementById('b').onclick = () => {{
        const u = new SpeechSynthesisUtterance({json.dumps(text)});
        u.lang = {json.dumps(lang_code)}; u.rate = 0.95;
        speechSynthesis.cancel(); speechSynthesis.speak(u);
      }};
      </script>""", height=50)
