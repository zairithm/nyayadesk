"""Risk desk: turns verdicts into a paper portfolio that obeys hard limits."""
from __future__ import annotations

from dataclasses import dataclass, field

from .market import name_of, sector_of
from .models import Action, Verdict

CAPITAL = 1_000_000.0  # ₹10 lakh paper money


@dataclass
class RiskRules:
    """Hard limits the risk desk will never break."""

    max_position: float = 0.10      # max 10% of capital in one stock
    max_sector: float = 0.25        # max 25% in one sector
    max_gross: float = 0.70         # keep at least 30% cash
    kelly_fraction: float = 0.25    # quarter-Kelly
    min_edge: float = 0.08          # need P(up) >= 58% to buy
    stop_sigma: float = 2.0         # stop-loss at 2 daily-sigma x sqrt(horizon)
    drawdown_kill: float = 0.08     # stop opening trades if the book is down 8%


@dataclass
class Position:
    """One paper position with its sizing explanation."""

    ticker: str
    sector: str
    weight: float
    rupees: float
    qty: int
    entry: float
    stop: float
    p_up: float
    why: str


@dataclass
class Book:
    """The paper portfolio: positions, rejected ideas, cash and risk notes."""

    positions: list[Position] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    cash: float = CAPITAL
    notes: list[str] = field(default_factory=list)


MIN_DAILY_VOL = 0.005          # floor so a quiet stock is never sized as risk-free
DEFAULT_DAILY_VOL = 0.02
KELLY_VOL_SCALE, MIN_KELLY_DENOM = 10.0, 0.05
MIN_WEIGHT = 0.005             # below this a position is not worth opening


@dataclass
class _Limits:
    """Running exposure while the book is built."""

    sector_used: dict[str, float] = field(default_factory=dict)
    gross: float = 0.0


def _kelly_weight(edge: float, sigma: float, rules: RiskRules) -> tuple[float, float]:
    """Raw Kelly fraction for a symmetric bet sized by volatility, and the capped quarter-Kelly weight."""
    kelly = (2 * edge) / max(sigma * KELLY_VOL_SCALE, MIN_KELLY_DENOM)
    return kelly, min(rules.max_position, rules.kelly_fraction * kelly)


def _size(v: Verdict, sigma: float, rules: RiskRules, limits: _Limits) -> Position | str:
    """Size one BUY under every limit. Returns a Position, or the reason it was rejected."""
    t, sec = v.ticker, sector_of(v.ticker)
    kelly, w = _kelly_weight(v.probability_up - 0.5, sigma, rules)
    room_sector = rules.max_sector - limits.sector_used.get(sec, 0.0)
    room_gross = rules.max_gross - limits.gross
    capped = min(w, room_sector, room_gross)
    if capped <= MIN_WEIGHT:
        which = "sector " + sec if room_sector <= room_gross else "gross exposure"
        return f"{name_of(t)}: limit reached ({which})."
    why = f"quarter-Kelly {rules.kelly_fraction * kelly:.1%}"
    if capped < w:
        why += f", cut to {capped:.1%} by {'sector' if room_sector < room_gross else 'gross'} limit"
    elif w == rules.max_position:
        why += f", capped at {rules.max_position:.0%} per stock"
    price = v.last_close or 0.0
    qty = int(CAPITAL * capped // price) if price else 0
    if qty <= 0:
        return f"{name_of(t)}: position too small for one share."
    stop = price * (1 - rules.stop_sigma * sigma)
    return Position(t, sec, capped, qty * price, qty, price, stop, v.probability_up, why)


def build_book(verdicts: list[Verdict], vols: dict[str, float], rules: RiskRules,
               current_drawdown: float = 0.0) -> Book:
    """Turn verdicts into a paper portfolio under per-stock, sector, gross and drawdown limits.

    Args:
        verdicts: One verdict per stock; only BUYs with enough edge are sized.
        vols: Daily volatility per ticker (fraction), used for Kelly sizing and stops.
        rules: Hard risk limits.
        current_drawdown: Book drawdown so far (negative); past the kill-switch nothing is opened.

    Returns:
        A Book with positions, rejected ideas (each with a reason), cash and risk notes.
    """
    book = Book()
    if current_drawdown <= -rules.drawdown_kill:
        book.notes.append(f"KILL-SWITCH: book drawdown {current_drawdown:.1%} breached {-rules.drawdown_kill:.0%}. "
                          "No new positions; existing ones run to their stops.")
        return book
    limits = _Limits()
    for v in sorted(verdicts, key=lambda v: -v.probability_up):
        if v.action != Action.BUY or v.probability_up - 0.5 < rules.min_edge:
            book.rejected.append(f"{name_of(v.ticker)}: {v.action} at P(up) {v.probability_up:.0%}; no trade.")
            continue
        sigma = max(vols.get(v.ticker, DEFAULT_DAILY_VOL), MIN_DAILY_VOL) * (v.horizon ** 0.5)
        pos = _size(v, sigma, rules, limits)
        if isinstance(pos, str):
            book.rejected.append(pos)
            continue
        book.positions.append(pos)
        limits.sector_used[pos.sector] = limits.sector_used.get(pos.sector, 0.0) + pos.weight
        limits.gross += pos.weight
        book.cash -= pos.rupees
    risk = sum(p.qty * (p.entry - p.stop) for p in book.positions)
    book.notes.append(f"Gross exposure {limits.gross:.0%}, cash ₹{book.cash:,.0f}. "
                      f"Worst case if every stop hits: -₹{risk:,.0f} ({risk / CAPITAL:.1%} of capital).")
    return book
