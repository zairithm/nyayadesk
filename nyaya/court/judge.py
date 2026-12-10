"""The Judge: turns sustained claims into a calibrated, explained probability.

Only sustained claims count. Quarantined items appear solely in a clearly labelled
"what if they were true" counterfactual, never in the forecast itself.
"""
from __future__ import annotations

import math

from ..models import (
    ADMITTED,
    QUARANTINED,
    SKEPTIC,
    SUSTAINED,
    Action,
    Claim,
    Confidence,
    FeedItem,
    PriceStats,
    Verdict,
)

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


def _counts(claim: Claim, ev: FeedItem, *, include_quarantined: bool) -> bool:
    """Whether a claim may enter the log-odds sum (sustained, or quarantined in the counterfactual)."""
    return claim.status == SUSTAINED or (include_quarantined and ev.verdict == QUARANTINED)


def _p_from(claims: list[Claim], items: dict[str, FeedItem], *, include_quarantined: bool = False
            ) -> tuple[float, float]:
    """Combine claims into P(up) via weighted log-odds, shrunk toward 50% when evidence is thin."""
    z, mass = 0.0, 0.0
    for claim in claims:
        ev = items.get(claim.evidence_id)
        if ev is None or not _counts(claim, ev, include_quarantined=include_quarantined):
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


def _action(p: float) -> Action:
    """Paper-trading call for a probability: only a clear edge is a BUY or AVOID."""
    if p >= BUY_AT:
        return Action.BUY
    return Action.AVOID if p <= AVOID_AT else Action.HOLD


def _confidence(mass: float) -> Confidence:
    """Confidence label from how much weighted evidence the verdict rests on."""
    if mass > HIGH_MASS:
        return Confidence.HIGH
    return Confidence.MEDIUM if mass > MEDIUM_MASS else Confidence.LOW


def judge(ticker: str, claims: list[Claim], items: list[FeedItem], stats: PriceStats, *, horizon: int = 5,
          data_note: str = "") -> Verdict:
    """Turn cross-examined claims into a calibrated, explained forecast.

    Args:
        ticker: NSE symbol on trial.
        claims: Claims after cross-examination (each sustained or struck).
        items: Every feed item relevant to this ticker, admitted or quarantined.
        stats: Price statistics from :func:`nyaya.market.price_stats`.
        horizon: Forecast horizon in trading days.
        data_note: Provenance of the price data, carried into the verdict.

    Returns:
        A Verdict whose probability is clamped to [P_FLOOR, P_CEIL].
    """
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
