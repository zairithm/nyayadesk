"""The courtroom: Bull Counsel, Bear Counsel, Forensic Skeptic and the Judge.

Each agent lives in its own module:

* :mod:`.counsel` - advocates argue from every item, rumours included;
* :mod:`.skeptic` - strikes claims that cite missing, misquoted or quarantined evidence;
* :mod:`.judge` - counts only sustained claims and returns a calibrated verdict.
"""
from __future__ import annotations

import pandas as pd

from ..market import price_stats
from ..models import FeedItem, Verdict
from .counsel import macro_event, news_claims, price_claims
from .judge import judge
from .skeptic import cross_examine

__all__ = ["cross_examine", "hold_trial", "judge", "macro_event", "news_claims", "price_claims"]


def hold_trial(ticker: str, feed: list[FeedItem], px: FeedItem, df: pd.DataFrame, *, horizon: int = 5,
               data_note: str = "") -> Verdict:
    """Run one full trial for `ticker`: counsels argue, skeptic cross-examines, judge rules.

    Args:
        ticker: NSE symbol on trial.
        feed: The screened feed (every item already admitted or quarantined).
        px: The price-tape evidence item for this ticker.
        df: OHLCV history for this ticker.
        horizon: Forecast horizon in trading days.
        data_note: Provenance of the price data.

    Returns:
        The Judge's Verdict, with every claim and ruling attached for the audit trail.
    """
    stats = price_stats(df)
    relevant = [px] + [i for i in feed if not i.tickers or ticker in i.tickers]
    claims = price_claims(ticker, px, stats) + news_claims(ticker, relevant)
    claims = cross_examine(claims, {i.id: i for i in relevant}, stats)
    return judge(ticker, claims, relevant, stats, horizon=horizon, data_note=data_note)
