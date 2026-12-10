"""Market data: NSE prices and headlines through yfinance, with a labelled offline fallback."""
from __future__ import annotations

import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from .models import FeedItem, Origin, PriceStats

log = logging.getLogger("nyaya")

UNIVERSE = {
    "RELIANCE.NS": ("Reliance Industries", "Energy & Conglomerate"),
    "HDFCBANK.NS": ("HDFC Bank", "Banks"),
    "ICICIBANK.NS": ("ICICI Bank", "Banks"),
    "INFY.NS": ("Infosys", "IT Services"),
    "TCS.NS": ("Tata Consultancy Services", "IT Services"),
    "DLF.NS": ("DLF", "Realty"),
    "MARUTI.NS": ("Maruti Suzuki", "Auto"),
    "BAJFINANCE.NS": ("Bajaj Finance", "NBFC"),
}
BENCHMARK = "^NSEI"

# How each sector tends to react to macro events (sign and rough size). Used by the agents.
MACRO_SENSITIVITY = {
    "rate_hike": {"Banks": +0.3, "NBFC": -0.6, "Realty": -0.8, "Auto": -0.5, "IT Services": -0.1,
                  "Energy & Conglomerate": -0.2},
    "rate_cut": {"Banks": -0.1, "NBFC": +0.6, "Realty": +0.8, "Auto": +0.5, "IT Services": +0.1,
                 "Energy & Conglomerate": +0.2},
    "rupee_weak": {"IT Services": +0.5, "Auto": -0.2, "Energy & Conglomerate": -0.3},
    "crude_up": {"Energy & Conglomerate": +0.2, "Auto": -0.4},
}


MIN_HISTORY_DAYS = 30           # fewer rows than this and a download is treated as failed
TRADING_DAYS_PER_YEAR = 252
MAX_NEWS_BODY = 600
MAX_NEWS_WORKERS = 8
VOL_WINDOW = 60


def name_of(t: str) -> str:
    """Company name for an NSE ticker (the ticker itself if unknown)."""
    return UNIVERSE.get(t, (t, ""))[0]


def sector_of(t: str) -> str:
    """Sector for an NSE ticker ('Other' if unknown)."""
    return UNIVERSE.get(t, ("", "Other"))[1]


def _simulated(ticker: str, days: int = 260) -> pd.DataFrame:
    """Deterministic random-walk prices, used only when live data is unavailable."""
    seed = int(hashlib.sha256(ticker.encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0004, 0.015, days)
    close = 1000 * np.exp(np.cumsum(r))
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=days)
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close,
                         "Volume": rng.integers(100_000, 1_000_000, days)}, index=idx)


def _download_batch(symbols: list[str], period: str) -> dict[str, pd.DataFrame]:
    """One yfinance batch download; tickers that come back empty are left out."""
    import yfinance as yf

    raw = yf.download(symbols, period=period, interval="1d", group_by="ticker",
                      auto_adjust=True, progress=False, threads=False)
    out: dict[str, pd.DataFrame] = {}
    for t in symbols:
        try:
            df = raw[t].dropna(how="all")
        except KeyError:  # ticker missing from the batch download
            continue
        if len(df) > MIN_HISTORY_DAYS:
            out[t] = df
    return out


def _download_one(ticker: str, period: str) -> pd.DataFrame | None:
    """Single-ticker retry (the yfinance cache can be locked briefly during a batch)."""
    try:
        import yfinance as yf

        df = yf.Ticker(ticker).history(period=period, auto_adjust=True)
    except Exception as e:  # noqa: BLE001 - network or rate-limit: caller falls back to simulated data
        log.warning("price retry failed for %s: %s", ticker, type(e).__name__)
        return None
    return df if len(df) > MIN_HISTORY_DAYS else None


def load_prices(tickers: list[str], period: str = "1y") -> tuple[dict[str, pd.DataFrame], str]:
    """Download end-of-day prices for the watchlist plus the NIFTY 50 benchmark.

    Args:
        tickers: NSE symbols (with the ``.NS`` suffix).
        period: yfinance history period, e.g. ``"1y"``.

    Returns:
        ``({ticker: OHLCV frame}, note)``. Any ticker that cannot be downloaded gets
        deterministic simulated prices, and the note names it so the UI can say so.
    """
    symbols = [*tickers, BENCHMARK]
    note = "Live NSE end-of-day prices from Yahoo Finance (yfinance)."
    try:
        out = _download_batch(symbols, period)
    except Exception as e:  # noqa: BLE001 - network blocked or rate-limited: use simulated data
        out, note = {}, f"yfinance unavailable ({type(e).__name__})."
    for t in (t for t in symbols if t not in out):
        df = _download_one(t, period)
        if df is not None:
            out[t] = df
    missing = [t for t in symbols if t not in out]
    for t in missing:
        out[t] = _simulated(t)
    if missing:
        note += f" SIMULATED prices used for: {', '.join(missing)} (not real data)."
    return out, note


def _ret(c: pd.Series, days: int) -> float:
    """Percent return over the last `days` sessions (0 if the history is too short)."""
    return float(c.iloc[-1] / c.iloc[-days - 1] - 1) * 100 if len(c) > days + 1 else 0.0


def price_stats(df: pd.DataFrame) -> PriceStats:
    """Trend, momentum and volatility statistics from an OHLCV frame.

    Args:
        df: Daily OHLCV history with a ``Close`` column, oldest first.

    Returns:
        PriceStats with returns and volatility in percent (``vol_daily`` as a fraction).
    """
    c = df["Close"].astype(float)
    r = c.pct_change().dropna()
    sma50 = c.rolling(50).mean().iloc[-1]
    sma200 = c.rolling(200).mean().iloc[-1] if len(c) >= 200 else c.mean()
    peak = c.cummax()
    return {
        "last": float(c.iloc[-1]), "date": c.index[-1].strftime("%Y-%m-%d"),
        "ret_1d": float(c.iloc[-1] / c.iloc[-2] - 1) * 100,
        "ret_20d": _ret(c, 20),
        "ret_60d": _ret(c, 60),
        "vol_ann": float(r.tail(VOL_WINDOW).std() * np.sqrt(TRADING_DAYS_PER_YEAR) * 100),
        "vol_daily": float(r.tail(VOL_WINDOW).std()),
        "sma50": float(sma50), "sma200": float(sma200),
        "dd_from_high": float(c.iloc[-1] / peak.iloc[-1] - 1) * 100,
    }


def price_evidence(ticker: str, df: pd.DataFrame, bench: pd.DataFrame | None, *,
                   simulated: bool) -> FeedItem:
    """The price tape as a citable evidence item, so counsels must quote it like any source."""
    s = price_stats(df)
    rel = ""
    if bench is not None and len(bench) > 21:
        b20 = float(bench["Close"].iloc[-1] / bench["Close"].iloc[-21] - 1) * 100
        rel = f" NIFTY 50 20-day return {b20:+.2f}%; relative strength {s['ret_20d'] - b20:+.2f} pts."
    trend = "above" if s["last"] > s["sma50"] else "below"
    long_trend = "above" if s["sma50"] > s["sma200"] else "below"
    body = (f"Close ₹{s['last']:,.2f} on {s['date']}. 1-day return {s['ret_1d']:+.2f}%. "
            f"20-day return {s['ret_20d']:+.2f}%. 60-day return {s['ret_60d']:+.2f}%. "
            f"Price is {trend} its 50-day average (₹{s['sma50']:,.2f}); 50-day average is {long_trend} "
            f"the 200-day average (₹{s['sma200']:,.2f}). Annualised volatility {s['vol_ann']:.1f}%. "
            f"Distance from 1-year high {s['dd_from_high']:+.1f}%.{rel}")
    src = "yfinance OHLCV (NSE)" if not simulated else "yfinance-SIMULATED (offline fallback)"
    return FeedItem(id=f"PX-{ticker.split('.', maxsplit=1)[0]}", title=f"{name_of(ticker)} price tape", body=body,
                    source=src, url=f"https://finance.yahoo.com/quote/{ticker}",
                    published=s["date"], tickers=[ticker], origin=Origin.PRICE)


def _news_url(c: dict[str, Any], n: dict[str, Any]) -> str:
    """Article link from either yfinance news format."""
    for key in ("canonicalUrl", "clickThroughUrl"):
        url = (c.get(key) or {}).get("url")
        if url:
            return str(url)
    return str(n.get("link") or "")


def _news_date(c: dict[str, Any], n: dict[str, Any]) -> str:
    """Publication date (YYYY-MM-DD) from either yfinance news format."""
    pub = str(c.get("pubDate") or "")
    if not pub and n.get("providerPublishTime"):
        pub = datetime.fromtimestamp(n["providerPublishTime"], tz=UTC).strftime("%Y-%m-%d")
    return pub[:10]


def _news_source(c: dict[str, Any], n: dict[str, Any]) -> str:
    """Publisher name from either yfinance news format."""
    return str((c.get("provider") or {}).get("displayName") or n.get("publisher") or "Yahoo Finance")


def _parse_news(ticker: str, i: int, n: dict[str, Any]) -> FeedItem | None:
    """Normalise one yfinance news record (old flat and new nested formats)."""
    c = n.get("content", n)
    title = c.get("title") or n.get("title") or ""
    if not title:
        return None
    body = (c.get("summary") or c.get("description") or "")[:MAX_NEWS_BODY]
    item_id = f"NW-{ticker.split('.', maxsplit=1)[0]}-{i + 1}"
    return FeedItem(id=item_id, title=title, body=body, source=_news_source(c, n),
                    url=_news_url(c, n), published=_news_date(c, n), tickers=[ticker], origin=Origin.LIVE)


def load_news(ticker: str, limit: int = 6) -> list[FeedItem]:
    """Real headlines for a ticker from yfinance. Empty list if unavailable."""
    try:
        import yfinance as yf
        news = yf.Ticker(ticker).news or []
    except Exception as e:  # noqa: BLE001 - network or API change: no news beats a crash
        log.warning("news unavailable for %s: %s", ticker, type(e).__name__)
        return []
    parsed = (_parse_news(ticker, i, n) for i, n in enumerate(news[:limit]))
    return [p for p in parsed if p is not None]


def load_news_many(tickers: list[str], limit: int = 5, timeout: float = 20.0) -> list[FeedItem]:
    """Fetch headlines for many tickers in parallel; a slow or failing ticker never blocks the rest."""
    out: list[FeedItem] = []
    with ThreadPoolExecutor(max_workers=min(MAX_NEWS_WORKERS, max(1, len(tickers)))) as pool:
        futures = {t: pool.submit(load_news, t, limit) for t in tickers}
        for t, fut in futures.items():  # keep watchlist order for reproducible IDs
            try:
                out.extend(fut.result(timeout=timeout))
            except FutureTimeout:
                log.warning("news fetch timed out for %s", t)
            except Exception as e:  # noqa: BLE001 - one bad ticker must not block the rest
                log.warning("news fetch failed for %s: %s", t, type(e).__name__)
    return out
