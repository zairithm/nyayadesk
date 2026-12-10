"""The plain data every tab renders from, built once per run in app.py."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import pandas as pd

from nyaya.models import FeedItem, Verdict
from nyaya.portfolio import RiskRules


@dataclass
class Context:
    """Everything a tab needs: settings, verdicts, the screened feed and prices."""

    tickers: list[str]
    horizon: int
    verdicts: dict[str, Verdict]
    feed: list[FeedItem]
    prices: dict[str, pd.DataFrame]
    rules: RiskRules
    drawdown: float
    hindi: bool
    rerun_desk: Callable[[tuple[FeedItem, ...]], dict[str, Verdict]]
