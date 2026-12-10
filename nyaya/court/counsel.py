"""Bull and Bear Counsel: advocates that argue from every item, rumours included.

Counsels are deliberately credulous. Filtering is the Forensic Skeptic's job, so
what a counsel *tries* to argue is visible in the courtroom even when it is struck.
"""
from __future__ import annotations

import re

from ..market import MACRO_SENSITIVITY, name_of, sector_of
from ..models import BEAR, BULL, Agent, Claim, FeedItem, Origin, PriceStats
from .quotes import sentence_with, sentences

POSITIVE = {
    "beat": 0.6, "beats estimates": 0.7, "record profit": 0.7, "profit rises": 0.6, "profit jumps": 0.7,
    "profit up": 0.5, "net profit rose": 0.6, "revenue rises": 0.5, "order win": 0.6, "wins order": 0.6,
    "bags order": 0.6, "upgrade": 0.6, "raises guidance": 0.7, "buyback": 0.5, "dividend": 0.3,
    "approval": 0.4, "expansion": 0.3, "strong demand": 0.5, "outperform": 0.4, "target raised": 0.5,
    "raises target": 0.5, "inflow": 0.3, "deal": 0.3, "partnership": 0.3, "acquire": 0.2, "growth": 0.2,
    "rally": 0.3, "surge": 0.3,
}
NEGATIVE = {
    "miss": 0.5, "misses estimates": 0.6, "profit falls": 0.6, "profit declines": 0.6, "net loss": 0.6,
    "downgrade": 0.6, "cuts guidance": 0.7, "probe": 0.5, "penalty": 0.4, "fine": 0.3, "lawsuit": 0.4,
    "resigns": 0.4, "weak demand": 0.5, "outflow": 0.3, "slowdown": 0.4, "target cut": 0.5,
    "cuts target": 0.5, "loss": 0.3, "fraud": 0.9, "scam": 0.9, "arrested": 0.9, "raid": 0.7,
    "default": 0.8, "insolvency": 0.9, "selloff": 0.4, "sell-off": 0.4, "plunge": 0.4, "slump": 0.4,
    "falls": 0.2, "decline": 0.2, "pressure": 0.2, "layoffs": 0.3,
    "value cut": 0.5, "fair value cut": 0.55, "assumptions ease": 0.4, "headwind": 0.4, "underperform": 0.4,
}
# Claim strengths for price-based arguments (before evidence weight).
TREND_STRENGTH = 0.35
MOMENTUM_STRENGTH = 0.25
RELATIVE_STRENGTH = 0.20
MOMENTUM_THRESHOLD_PCT = 2.0      # 20-day move needed before counsel calls it momentum
RS_THRESHOLD_PTS = 1.5            # out/under-performance vs NIFTY needed to argue it
MIN_MACRO_SENSITIVITY = 0.1
MAX_MACRO_STRENGTH = 0.8

MACRO_REASON = {"rate_hike": "higher rates", "rate_cut": "lower rates", "rupee_weak": "a weaker rupee",
                "crude_up": "costlier crude"}


def _find(text: str, lexicon: dict[str, float]) -> tuple[float, str, str]:
    """Strongest lexicon hit as (strength, keyword, sentence containing it)."""
    best = (0.0, "", "")
    for sent in sentences(text):
        low = sent.lower()
        for keyword, strength in lexicon.items():
            if strength > best[0] and re.search(rf"\b{re.escape(keyword)}", low):
                best = (strength, keyword, sent)
    return best


def _side(stance: float) -> tuple[Agent, int]:
    """Agent and stance sign for a positive or negative argument."""
    return (BULL, 1) if stance > 0 else (BEAR, -1)


def macro_event(text: str) -> str:
    """Classify a headline as a macro shock (rate hike/cut, weak rupee, crude spike) or ''."""
    t = text.lower()
    if re.search(r"repo rate|policy rate|rbi|interest rate", t):
        if re.search(r"hike|hikes|hiked|raise|raised|raises|increase|increased|tighten", t):
            return "rate_hike"
        if re.search(r"\bcut|cuts|reduce|reduced|lower|lowers|ease", t):
            return "rate_cut"
    if re.search(r"rupee (falls|slides|weakens|hits record low|depreciat)", t):
        return "rupee_weak"
    if re.search(r"crude (jumps|surges|rises|spikes)|oil prices (jump|surge|rise)", t):
        return "crude_up"
    return ""

def _trend_claim(ticker: str, px: FeedItem, stats: PriceStats, sents: list[str]) -> Claim:
    up = stats["last"] > stats["sma50"]
    agent, stance = _side(1 if up else -1)
    word = "above" if up else "below"
    direction = "up" if up else "down"
    return Claim(agent, stance,
                 f"{name_of(ticker)} trades {word} its 50-day average: the short-term trend is {direction}.",
                 px.id, sentence_with(sents, "50-day average"), TREND_STRENGTH)


def _momentum_claim(px: FeedItem, stats: PriceStats, sents: list[str]) -> Claim | None:
    ret = stats["ret_20d"]
    if abs(ret) <= MOMENTUM_THRESHOLD_PCT:
        return None
    agent, stance = _side(ret)
    word = "up" if ret > 0 else "down"
    return Claim(agent, stance, f"Momentum: {word} {abs(ret):.1f}% over 20 sessions.",
                 px.id, sentence_with(sents, "20-day return"), MOMENTUM_STRENGTH)


def _relative_strength_claim(px: FeedItem, sents: list[str]) -> Claim | None:
    match = re.search(r"relative strength ([+-][\d.]+)", px.body)
    if not match:
        return None
    rs = float(match.group(1))
    if abs(rs) <= RS_THRESHOLD_PTS:
        return None
    agent, stance = _side(rs)
    word = "Beating" if rs > 0 else "Lagging"
    return Claim(agent, stance, f"{word} the NIFTY 50 by {abs(rs):.1f} points over 20 days.",
                 px.id, sentence_with(sents, "relative strength"), RELATIVE_STRENGTH)


def price_claims(ticker: str, px: FeedItem, stats: PriceStats) -> list[Claim]:
    """Arguments both counsels can make from the price tape alone."""
    sents = sentences(px.body)
    optional = [_momentum_claim(px, stats, sents), _relative_strength_claim(px, sents)]
    return [_trend_claim(ticker, px, stats, sents)] + [c for c in optional if c is not None]


def _macro_claim(item: FeedItem, event: str, sector: str) -> Claim | None:
    """A sector-level argument from a macro shock, if this sector is sensitive to it."""
    sens = MACRO_SENSITIVITY.get(event, {}).get(sector, 0.0)
    if abs(sens) < MIN_MACRO_SENSITIVITY:
        return None
    sents = sentences(item.text)
    quote = next((s for s in sents if re.search(r"rate|rupee|crude|oil", s, re.IGNORECASE)), sents[0])
    agent, stance = _side(sens)
    effect = "a tailwind" if sens > 0 else "a headwind"
    return Claim(agent, stance, f"Macro: {MACRO_REASON[event]} are historically {effect} for {sector}.",
                 item.id, quote, min(MAX_MACRO_STRENGTH, abs(sens)))


def _headline_claim(item: FeedItem) -> Claim | None:
    """The strongest bullish or bearish phrase in a company headline."""
    pos_w, pos_k, pos_s = _find(item.text, POSITIVE)
    neg_w, neg_k, neg_s = _find(item.text, NEGATIVE)
    if pos_w >= neg_w and pos_w > 0:
        return Claim(BULL, +1, f"News: “{pos_k}” in {item.source} coverage.", item.id, pos_s, pos_w)
    if neg_w > pos_w:
        return Claim(BEAR, -1, f"News: “{neg_k}” in {item.source} coverage.", item.id, neg_s, neg_w)
    return None


def _news_claim(ticker: str, item: FeedItem, sector: str) -> Claim | None:
    """Route one feed item to the macro or headline argument, if it concerns this ticker."""
    if item.origin == Origin.PRICE or (item.tickers and ticker not in item.tickers):
        return None
    event = macro_event(item.text)
    if event:
        return _macro_claim(item, event, sector)
    return _headline_claim(item) if item.tickers else None


def news_claims(ticker: str, items: list[FeedItem]) -> list[Claim]:
    """Arguments counsels draw from news and macro items (rumours included, on purpose)."""
    sector = sector_of(ticker)
    claims = (_news_claim(ticker, item, sector) for item in items)
    return [c for c in claims if c is not None]
