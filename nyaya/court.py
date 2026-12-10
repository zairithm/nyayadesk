"""The courtroom: Bull Counsel, Bear Counsel, Forensic Skeptic and the Judge.

Counsels are advocates: they try to use *every* item in the feed, including
rumours. The Forensic Skeptic cross-examines each claim and strikes anything
whose citation is not admitted evidence or whose quote is not in the source.
The Judge only counts sustained claims.
"""
from __future__ import annotations

import math
import re

from .guard import _normalise
from .market import MACRO_SENSITIVITY, name_of, price_stats, sector_of
from .models import Claim, FeedItem, Verdict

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


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", _normalise(text))
    return [p.strip() for p in parts if len(p.strip()) > 3]


def _find(text: str, lexicon: dict[str, float]) -> tuple[float, str, str]:
    """Strongest lexicon hit → (strength, keyword, sentence containing it)."""
    best = (0.0, "", "")
    for sent in _sentences(text):
        low = sent.lower()
        for k, w in lexicon.items():
            if re.search(rf"\b{re.escape(k)}", low) and w > best[0]:
                best = (w, k, sent)
    return best


def macro_event(text: str) -> str:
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
def price_claims(ticker: str, px: FeedItem, stats: dict) -> list[Claim]:
    out = []
    sents = _sentences(px.body)

    def q(word: str) -> str:
        return next((s for s in sents if word in s), sents[0])

    if stats["last"] > stats["sma50"]:
        out.append(Claim("Bull Counsel", +1, f"{name_of(ticker)} trades above its 50-day average: the short-term trend is up.",
                         px.id, q("50-day average"), 0.35))
    else:
        out.append(Claim("Bear Counsel", -1, f"{name_of(ticker)} trades below its 50-day average: the short-term trend is down.",
                         px.id, q("50-day average"), 0.35))
    if stats["ret_20d"] > 2:
        out.append(Claim("Bull Counsel", +1, f"Momentum: up {stats['ret_20d']:.1f}% over 20 sessions.", px.id, q("20-day return"), 0.25))
    elif stats["ret_20d"] < -2:
        out.append(Claim("Bear Counsel", -1, f"Momentum: down {abs(stats['ret_20d']):.1f}% over 20 sessions.", px.id, q("20-day return"), 0.25))
    if "relative strength" in px.body:
        m = re.search(r"relative strength ([+-][\d.]+)", px.body)
        if m:
            rs = float(m.group(1))
            if abs(rs) > 1.5:
                out.append(Claim("Bull Counsel" if rs > 0 else "Bear Counsel", 1 if rs > 0 else -1,
                                 f"{'Beating' if rs > 0 else 'Lagging'} the NIFTY 50 by {abs(rs):.1f} points over 20 days.",
                                 px.id, q("relative strength"), 0.2))
    return out


def news_claims(ticker: str, items: list[FeedItem]) -> list[Claim]:
    out = []
    sector = sector_of(ticker)
    for it in items:
        if it.origin == "price":
            continue
        if it.tickers and ticker not in it.tickers:
            continue
        ev = macro_event(it.text)
        if ev and (not it.tickers or ticker in it.tickers):
            sens = MACRO_SENSITIVITY.get(ev, {}).get(sector, 0.0)
            if abs(sens) >= 0.1:
                sent = next((s for s in _sentences(it.text) if re.search(r"rate|rupee|crude|oil", s, re.I)),
                            _sentences(it.text)[0])
                who = "Bull Counsel" if sens > 0 else "Bear Counsel"
                why = {"rate_hike": "higher rates", "rate_cut": "lower rates", "rupee_weak": "a weaker rupee",
                       "crude_up": "costlier crude"}[ev]
                out.append(Claim(who, 1 if sens > 0 else -1,
                                 f"Macro: {why} are historically {'a tailwind' if sens > 0 else 'a headwind'} for {sector}.",
                                 it.id, sent, min(0.8, abs(sens))))
            continue
        if not it.tickers:
            continue
        pw, pk, ps = _find(it.text, POSITIVE)
        nw, nk, ns = _find(it.text, NEGATIVE)
        if pw >= nw and pw > 0:
            out.append(Claim("Bull Counsel", +1, f"News: “{pk}” in {it.source} coverage.", it.id, ps, pw))
        if nw > pw and nw > 0:
            out.append(Claim("Bear Counsel", -1, f"News: “{nk}” in {it.source} coverage.", it.id, ns, nw))
    return out


# ---------------------------------------------------------- forensic skeptic
def cross_examine(claims: list[Claim], items: dict[str, FeedItem], stats: dict) -> list[Claim]:
    extra = []
    for c in claims:
        ev = items.get(c.evidence_id)
        if ev is None:
            c.status, c.ruling = "struck", "Objection sustained: cites evidence that does not exist."
        elif _normalise(c.quote).lower() not in _normalise(ev.text).lower():
            c.status, c.ruling = "struck", "Objection sustained: quoted passage not found in the source."
        elif ev.verdict != "admitted":
            c.status = "struck"
            c.ruling = "Objection sustained: relies on quarantined evidence (" + ", ".join(ev.flags) + ")."
        else:
            c.status, c.ruling = "sustained", f"Overruled: citation verified, evidence weight {ev.weight:.2f}."
    px_id = next((k for k, v in items.items() if v.origin == "price"), None)
    if px_id:
        px = items[px_id]
        sents = _sentences(px.body)
        vol_s = next((s for s in sents if "volatility" in s), sents[0])
        if stats["ret_20d"] > 12:
            extra.append(Claim("Forensic Skeptic", -1, "Overextended: a 20-day gain this large often mean-reverts.",
                               px_id, next(s for s in sents if "20-day return" in s), 0.2, "sustained",
                               "Skeptic note: momentum may already be priced in."))
        if stats["ret_20d"] < -12:
            extra.append(Claim("Forensic Skeptic", +1, "Oversold: a 20-day fall this large often sees a relief bounce.",
                               px_id, next(s for s in sents if "20-day return" in s), 0.2, "sustained",
                               "Skeptic note: selling may be exhausted."))
        if stats["vol_ann"] > 35:
            extra.append(Claim("Forensic Skeptic", 0, f"High volatility ({stats['vol_ann']:.0f}% a year): any forecast here is noisy.",
                               px_id, vol_s, 0.0, "sustained", "Skeptic note: confidence reduced."))
    return claims + extra


# -------------------------------------------------------------------- judge
def _p_from(claims: list[Claim], items: dict[str, FeedItem], include_quarantined: bool = False) -> tuple[float, float]:
    z, mass = 0.0, 0.0
    for c in claims:
        ev = items.get(c.evidence_id)
        if ev is None:
            continue
        ok = c.status == "sustained" or (include_quarantined and ev.verdict == "quarantined")
        if not ok:
            continue
        w = ev.weight if ev.verdict == "admitted" else 0.8
        z += c.stance * c.strength * w * 1.1
        mass += c.strength * w
    p_raw = 1 / (1 + math.exp(-z))
    conf = min(1.0, mass / 1.5)
    return 0.5 + (p_raw - 0.5) * (0.25 + 0.5 * conf), mass


def judge(ticker: str, claims: list[Claim], items: list[FeedItem], stats: dict, horizon: int = 5,
          data_note: str = "") -> Verdict:
    by_id = {i.id: i for i in items}
    p, mass = _p_from(claims, by_id)
    if any(c.agent == "Forensic Skeptic" and c.stance == 0 for c in claims):
        p = 0.5 + (p - 0.5) * 0.8
    p = max(0.25, min(0.75, p))  # 5-day direction is hard: we refuse to claim more than 75%
    sigma = stats["vol_daily"] * math.sqrt(horizon) * 100
    exp_move = (p - 0.5) * 2 * sigma * 0.8
    conf = "High" if mass > 1.4 else "Medium" if mass > 0.7 else "Low"
    action = "BUY" if p >= 0.58 else "AVOID" if p <= 0.42 else "HOLD"

    sustained = sorted([c for c in claims if c.status == "sustained" and c.stance != 0],
                       key=lambda c: -abs(c.score) * by_id[c.evidence_id].weight)
    drivers = [f"{'▲' if c.stance > 0 else '▼'} {c.text} [{c.evidence_id}]" for c in sustained[:4]]

    change = []
    if stats["last"] > stats["sma50"]:
        change.append(f"A close below the 50-day average (₹{stats['sma50']:,.0f}) would flip the trend argument to the bears.")
    else:
        change.append(f"A close back above the 50-day average (₹{stats['sma50']:,.0f}) would flip the trend argument to the bulls.")
    quarantined = [i for i in items if i.verdict == "quarantined" and (not i.tickers or ticker in i.tickers)]
    if quarantined:
        p_bad, _ = _p_from(claims, by_id, include_quarantined=True)
        p_bad = max(0.25, min(0.75, p_bad))
        if abs(p_bad - p) >= 0.005:
            change.append(f"If the quarantined items were true and confirmed (exchange filing or a second credible source), "
                          f"P(up) would be {p_bad:.0%} instead of {p:.0%}. Shown for transparency; they are NOT used.")
    opp = [c for c in sustained if (c.stance > 0) != (p >= 0.5)]
    if opp:
        change.append(f"If “{opp[0].text}” strengthens, the call moves toward {'up' if opp[0].stance > 0 else 'down'}.")
    change.append("Any SEBI/NSE/BSE filing on this company is checked first and outranks every news story.")

    return Verdict(ticker=ticker, probability_up=round(p, 3), horizon=horizon, expected_move_pct=round(exp_move, 2),
                   band_low_pct=round(exp_move - 1.28 * sigma, 2), band_high_pct=round(exp_move + 1.28 * sigma, 2),
                   confidence=conf, action=action, claims=claims,
                   admitted=[i for i in items if i.verdict == "admitted" and (not i.tickers or ticker in i.tickers)],
                   quarantined=quarantined, change_my_mind=change, drivers=drivers,
                   last_close=stats["last"], data_note=data_note)


def hold_trial(ticker: str, feed: list[FeedItem], px: FeedItem, df, horizon: int = 5, data_note: str = "") -> Verdict:
    stats = price_stats(df)
    relevant = [px] + [i for i in feed if not i.tickers or ticker in i.tickers]
    claims = price_claims(ticker, px, stats) + news_claims(ticker, relevant)
    claims = cross_examine(claims, {i.id: i for i in relevant}, stats)
    return judge(ticker, claims, relevant, stats, horizon, data_note)
