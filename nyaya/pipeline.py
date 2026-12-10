"""The whole desk as one pure function: feed + prices in, verdicts out.

Kept free of Streamlit so it can be unit-tested and reused (CLI, API, batch).
"""
from __future__ import annotations

import logging
from copy import deepcopy
from dataclasses import dataclass

import pandas as pd

from .court import hold_trial
from .guard import screen
from .market import BENCHMARK, price_evidence, price_stats
from .models import Admission, FeedItem, Verdict

log = logging.getLogger("nyaya")


@dataclass
class DeskResult:
    """Verdicts per ticker plus the screened feed they were built from."""

    verdicts: dict[str, Verdict]
    feed: list[FeedItem]


def run_desk(tickers: list[str], prices: dict[str, pd.DataFrame], news: list[FeedItem], *,
             extra_items: list[FeedItem] | None = None, horizon: int = 5, note: str = "") -> DeskResult:
    """Screen every item once, then hold one trial per ticker.

    Inputs are copied, so cached news objects are never mutated.
    """
    feed = [deepcopy(i) for i in news] + [deepcopy(i) for i in (extra_items or [])]
    moves = {t: price_stats(prices[t])["ret_1d"] for t in tickers}
    screen(feed, moves)
    bench = prices.get(BENCHMARK)
    verdicts: dict[str, Verdict] = {}
    for t in tickers:
        simulated = "SIMULATED" in note and t in note
        px = price_evidence(t, prices[t], bench, simulated=simulated)
        screen([px])
        verdicts[t] = hold_trial(t, feed, px, prices[t], horizon=horizon, data_note=note)
    q = sum(i.verdict == Admission.QUARANTINED for i in feed)
    log.info("desk run: %d tickers, %d items, %d quarantined", len(tickers), len(feed), q)
    return DeskResult(verdicts, feed)
