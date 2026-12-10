"""The courtroom: Bull Counsel, Bear Counsel, Forensic Skeptic and the Judge.

Counsels are advocates: they try to use *every* item in the feed, including
rumours. The Forensic Skeptic cross-examines each claim and strikes anything
whose citation is not admitted evidence or whose quote is not in the source.
The Judge only counts sustained claims.
"""
from __future__ import annotations

import math
import re

import pandas as pd

from .guard import normalise
from .market import MACRO_SENSITIVITY, name_of, price_stats, sector_of
from .models import (
    ADMITTED,
    BEAR,
    BULL,
    QUARANTINED,
    SKEPTIC,
    STRUCK,
    SUSTAINED,
    Claim,
    FeedItem,
    PriceStats,
    Verdict,
)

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
SKEPTIC_STRENGTH = 0.20
MOMENTUM_THRESHOLD_PCT = 2.0      # 20-day move needed before counsel calls it momentum
RS_THRESHOLD_PTS = 1.5            # out/under-performance vs NIFTY needed to argue it
OVEREXTENDED_PCT = 12.0           # 20-day move the skeptic calls stretched
HIGH_VOL_PCT = 35.0               # annualised volatility the skeptic calls noisy
MIN_MACRO_SENSITIVITY = 0.1
MAX_MACRO_STRENGTH = 0.8

MACRO_REASON = {"rate_hike": "higher rates", "rate_cut": "lower rates", "rupee_weak": "a weaker rupee",
                "crude_up": "costlier crude"}
MIN_SENTENCE_CHARS = 4


def _sentences(text: str) -> list[str]:
    """Split text into sentences after Unicode normalisation."""
    parts = re.split(r"(?<=[.!?])\s+|\n+", normalise(text))
    return [p.strip() for p in parts if len(p.strip()) >= MIN_SENTENCE_CHARS]


def _sentence_with(sentences: list[str], needle: str) -> str:
    """First sentence containing `needle`, else the first sentence."""
    return next((s for s in sentences if needle in s), sentences[0])


def _find(text: str, lexicon: dict[str, float]) -> tuple[float, str, str]:
    """Strongest lexicon hit as (strength, keyword, sentence containing it)."""
    best = (0.0, "", "")
    for sent in _sentences(text):
        low = sent.lower()
        for keyword, strength in lexicon.items():
            if strength > best[0] and re.search(rf"\b{re.escape(keyword)}", low):
                best = (strength, keyword, sent)
    return best


def _side(stance: float) -> tuple[str, int]:
    """Agent name and stance sign for a positive or negative argument."""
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


# ------------------------------------------------------------------ counsels
def _trend_claim(ticker: str, px: FeedItem, stats: PriceStats, sentences: list[str]) -> Claim:
    up = stats["last"] > stats["sma50"]
    agent, stance = _side(1 if up else -1)
    word = "above" if up else "below"
    direction = "up" if up else "down"
    return Claim(agent, stance,
                 f"{name_of(ticker)} trades {word} its 50-day average: the short-term trend is {direction}.",
                 px.id, _sentence_with(sentences, "50-day average"), TREND_STRENGTH)


def _momentum_claim(px: FeedItem, stats: PriceStats, sentences: list[str]) -> Claim | None:
    ret = stats["ret_20d"]
    if abs(ret) <= MOMENTUM_THRESHOLD_PCT:
        return None
    agent, stance = _side(ret)
    word = "up" if ret > 0 else "down"
    return Claim(agent, stance, f"Momentum: {word} {abs(ret):.1f}% over 20 sessions.",
                 px.id, _sentence_with(sentences, "20-day return"), MOMENTUM_STRENGTH)


def _relative_strength_claim(px: FeedItem, sentences: list[str]) -> Claim | None:
    match = re.search(r"relative strength ([+-][\d.]+)", px.body)
    if not match:
        return None
    rs = float(match.group(1))
    if abs(rs) <= RS_THRESHOLD_PTS:
        return None
    agent, stance = _side(rs)
    word = "Beating" if rs > 0 else "Lagging"
    return Claim(agent, stance, f"{word} the NIFTY 50 by {abs(rs):.1f} points over 20 days.",
                 px.id, _sentence_with(sentences, "relative strength"), RELATIVE_STRENGTH)


def price_claims(ticker: str, px: FeedItem, stats: PriceStats) -> list[Claim]:
    """Arguments both counsels can make from the price tape alone."""
    sentences = _sentences(px.body)
    optional = [_momentum_claim(px, stats, sentences), _relative_strength_claim(px, sentences)]
    return [_trend_claim(ticker, px, stats, sentences)] + [c for c in optional if c is not None]


def _macro_claim(item: FeedItem, event: str, sector: str) -> Claim | None:
    """A sector-level argument from a macro shock, if this sector is sensitive to it."""
    sens = MACRO_SENSITIVITY.get(event, {}).get(sector, 0.0)
    if abs(sens) < MIN_MACRO_SENSITIVITY:
        return None
    sentences = _sentences(item.text)
    quote = next((s for s in sentences if re.search(r"rate|rupee|crude|oil", s, re.I)), sentences[0])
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
    if item.origin == "price" or (item.tickers and ticker not in item.tickers):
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


# ---------------------------------------------------------- forensic skeptic
def _rule_on(claim: Claim, items: dict[str, FeedItem]) -> None:
    """Sustain or strike one claim based on its citation."""
    ev = items.get(claim.evidence_id)
    if ev is None:
        claim.status, claim.ruling = STRUCK, "Objection sustained: cites evidence that does not exist."
    elif normalise(claim.quote).lower() not in normalise(ev.text).lower():
        claim.status, claim.ruling = STRUCK, "Objection sustained: quoted passage not found in the source."
    elif ev.verdict != ADMITTED:
        claim.status = STRUCK
        claim.ruling = "Objection sustained: relies on quarantined evidence (" + ", ".join(ev.flags) + ")."
    else:
        claim.status, claim.ruling = SUSTAINED, f"Overruled: citation verified, evidence weight {ev.weight:.2f}."


def _skeptic_notes(px: FeedItem, stats: PriceStats) -> list[Claim]:
    """Counter-arguments the skeptic raises from the price tape itself."""
    sentences = _sentences(px.body)
    ret_quote = _sentence_with(sentences, "20-day return")
    notes: list[Claim] = []
    if stats["ret_20d"] > OVEREXTENDED_PCT:
        notes.append(Claim(SKEPTIC, -1, "Overextended: a 20-day gain this large often mean-reverts.",
                           px.id, ret_quote, SKEPTIC_STRENGTH, SUSTAINED,
                           "Skeptic note: momentum may already be priced in."))
    if stats["ret_20d"] < -OVEREXTENDED_PCT:
        notes.append(Claim(SKEPTIC, +1, "Oversold: a 20-day fall this large often sees a relief bounce.",
                           px.id, ret_quote, SKEPTIC_STRENGTH, SUSTAINED, "Skeptic note: selling may be exhausted."))
    if stats["vol_ann"] > HIGH_VOL_PCT:
        notes.append(Claim(SKEPTIC, 0, f"High volatility ({stats['vol_ann']:.0f}% a year): any forecast here is noisy.",
                           px.id, _sentence_with(sentences, "volatility"), 0.0, SUSTAINED,
                           "Skeptic note: confidence reduced."))
    return notes


def cross_examine(claims: list[Claim], items: dict[str, FeedItem], stats: PriceStats) -> list[Claim]:
    """Rule on every claim, then add the skeptic's own notes from the price tape."""
    for claim in claims:
        _rule_on(claim, items)
    px = next((v for v in items.values() if v.origin == "price"), None)
    return claims + (_skeptic_notes(px, stats) if px else [])


# -------------------------------------------------------------------- judge
# Calibration constants (named so every number in a verdict can be traced).
LOG_ODDS_SCALE = 1.1          # how strongly one unit of weighted evidence moves the log-odds
QUARANTINE_COUNTERFACTUAL_W = 0.8   # weight given to quarantined items in the "what if true" view only
FULL_CONFIDENCE_MASS = 1.5    # evidence mass at which we stop shrinking toward 50%
MIN_SHRINK, SHRINK_RANGE = 0.25, 0.5
SKEPTIC_VOL_DAMPING = 0.8     # high volatility pulls the call 20% closer to 50%
P_FLOOR, P_CEIL = 0.25, 0.75  # 5-day direction is hard: never claim more than 75%
BUY_AT, AVOID_AT = 0.58, 0.42
HIGH_MASS, MEDIUM_MASS = 1.4, 0.7
Z_80 = 1.28                   # z-score of an 80% two-sided range
MOVE_SCALE = 0.8              # expected move = edge x sigma x this
MIN_COUNTERFACTUAL_SHIFT = 0.005
TOP_DRIVERS = 4


def _clamp(p: float) -> float:
    """Keep a probability inside the honest range [P_FLOOR, P_CEIL]."""
    return max(P_FLOOR, min(P_CEIL, p))


def _counts(claim: Claim, ev: FeedItem, include_quarantined: bool) -> bool:
    return claim.status == SUSTAINED or (include_quarantined and ev.verdict == QUARANTINED)


def _p_from(claims: list[Claim], items: dict[str, FeedItem], *, include_quarantined: bool = False
            ) -> tuple[float, float]:
    """Combine claims into P(up) via weighted log-odds, shrunk toward 50% when evidence is thin."""
    z, mass = 0.0, 0.0
    for claim in claims:
        ev = items.get(claim.evidence_id)
        if ev is None or not _counts(claim, ev, include_quarantined):
            continue
        w = ev.weight if ev.verdict == ADMITTED else QUARANTINE_COUNTERFACTUAL_W
        z += claim.stance * claim.strength * w * LOG_ODDS_SCALE
        mass += claim.strength * w
    p_raw = 1 / (1 + math.exp(-z))
    conf = min(1.0, mass / FULL_CONFIDENCE_MASS)
    return 0.5 + (p_raw - 0.5) * (MIN_SHRINK + SHRINK_RANGE * conf), mass


def _drivers(claims: list[Claim], by_id: dict[str, FeedItem]) -> list[Claim]:
    """Sustained, directional claims ordered by their effective weight."""
    return sorted((c for c in claims if c.status == SUSTAINED and c.stance != 0),
                  key=lambda c: -abs(c.score) * by_id[c.evidence_id].weight)


def _change_my_mind(p: float, stats: PriceStats, claims: list[Claim], by_id: dict[str, FeedItem], *,
                    quarantined: list[FeedItem], drivers: list[Claim]) -> list[str]:
    """Concrete events that would flip or move the verdict."""
    sma = f"₹{stats['sma50']:,.0f}"
    if stats["last"] > stats["sma50"]:
        out = [f"A close below the 50-day average ({sma}) would flip the trend argument to the bears."]
    else:
        out = [f"A close back above the 50-day average ({sma}) would flip the trend argument to the bulls."]
    if quarantined:
        p_bad = _clamp(_p_from(claims, by_id, include_quarantined=True)[0])
        if abs(p_bad - p) >= MIN_COUNTERFACTUAL_SHIFT:
            out.append("If the quarantined items were true and confirmed (exchange filing or a second credible "
                       f"source), P(up) would be {p_bad:.0%} instead of {p:.0%}. Shown for transparency; "
                       "they are NOT used.")
    opposing = [c for c in drivers if (c.stance > 0) != (p >= 0.5)]
    if opposing:
        out.append(f"If “{opposing[0].text}” strengthens, the call moves toward "
                   f"{'up' if opposing[0].stance > 0 else 'down'}.")
    out.append("Any SEBI/NSE/BSE filing on this company is checked first and outranks every news story.")
    return out


def _relevant(items: list[FeedItem], ticker: str, verdict: str) -> list[FeedItem]:
    """Items with the given verdict that concern this ticker or the whole market."""
    return [i for i in items if i.verdict == verdict and (not i.tickers or ticker in i.tickers)]


def _action(p: float) -> str:
    return "BUY" if p >= BUY_AT else "AVOID" if p <= AVOID_AT else "HOLD"


def _confidence(mass: float) -> str:
    return "High" if mass > HIGH_MASS else "Medium" if mass > MEDIUM_MASS else "Low"


def judge(ticker: str, claims: list[Claim], items: list[FeedItem], stats: PriceStats, *, horizon: int = 5,
          data_note: str = "") -> Verdict:
    """Turn cross-examined claims into a calibrated, explained forecast."""
    by_id = {i.id: i for i in items}
    p, mass = _p_from(claims, by_id)
    if any(c.agent == SKEPTIC and c.stance == 0 for c in claims):
        p = 0.5 + (p - 0.5) * SKEPTIC_VOL_DAMPING
    p = _clamp(p)
    sigma = stats["vol_daily"] * math.sqrt(horizon) * 100
    exp_move = (p - 0.5) * 2 * sigma * MOVE_SCALE
    drivers = _drivers(claims, by_id)
    quarantined = _relevant(items, ticker, QUARANTINED)
    return Verdict(
        ticker=ticker, probability_up=round(p, 3), horizon=horizon, expected_move_pct=round(exp_move, 2),
        band_low_pct=round(exp_move - Z_80 * sigma, 2), band_high_pct=round(exp_move + Z_80 * sigma, 2),
        confidence=_confidence(mass), action=_action(p),
        claims=claims, admitted=_relevant(items, ticker, ADMITTED), quarantined=quarantined,
        change_my_mind=_change_my_mind(p, stats, claims, by_id, quarantined=quarantined, drivers=drivers),
        drivers=[f"{'▲' if c.stance > 0 else '▼'} {c.text} [{c.evidence_id}]" for c in drivers[:TOP_DRIVERS]],
        last_close=stats["last"], data_note=data_note)


def hold_trial(ticker: str, feed: list[FeedItem], px: FeedItem, df: pd.DataFrame, *, horizon: int = 5,
               data_note: str = "") -> Verdict:
    """Run one full trial for `ticker`: counsels argue, skeptic cross-examines, judge rules."""
    stats = price_stats(df)
    relevant = [px] + [i for i in feed if not i.tickers or ticker in i.tickers]
    claims = price_claims(ticker, px, stats) + news_claims(ticker, relevant)
    claims = cross_examine(claims, {i.id: i for i in relevant}, stats)
    return judge(ticker, claims, relevant, stats, horizon=horizon, data_note=data_note)
