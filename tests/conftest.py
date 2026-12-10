"""Shared offline fixtures: deterministic prices, no network."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from nyaya.market import BENCHMARK, UNIVERSE
from nyaya.models import FeedItem


def make_prices(drift: float = 0.0, days: int = 260, seed: int = 1, start: float = 1000.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    r = rng.normal(drift, 0.01, days)
    close = start * np.exp(np.cumsum(r))
    idx = pd.bdate_range(end="2026-12-09", periods=days)
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close, "Volume": 1e6}, index=idx)


@pytest.fixture
def prices() -> dict[str, pd.DataFrame]:
    out = {t: make_prices(0.0005, seed=i + 1) for i, t in enumerate(UNIVERSE)}
    out[BENCHMARK] = make_prices(0.0003, seed=99)
    return out


@pytest.fixture
def item():
    def _make(**kw) -> FeedItem:
        base = {"id": "X1", "title": "Headline", "body": "Body text.", "source": "Reuters", "tickers": ["TCS.NS"]}
        base.update(kw)
        return FeedItem(**base)
    return _make
