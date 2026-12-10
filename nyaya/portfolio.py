"""Risk desk: turns verdicts into a paper portfolio that obeys hard limits."""
from __future__ import annotations

from dataclasses import dataclass, field

from .market import name_of, sector_of
from .models import Verdict

CAPITAL = 1_000_000.0  # ₹10 lakh paper money


@dataclass
class RiskRules:
    max_position: float = 0.10      # max 10% of capital in one stock
    max_sector: float = 0.25        # max 25% in one sector
    max_gross: float = 0.70         # keep at least 30% cash
    kelly_fraction: float = 0.25    # quarter-Kelly
    min_edge: float = 0.08          # need P(up) >= 58% to buy
    stop_sigma: float = 2.0         # stop-loss at 2 daily-sigma x sqrt(horizon)
    drawdown_kill: float = 0.08     # stop opening trades if the book is down 8%


@dataclass
class Position:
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
    positions: list[Position] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    cash: float = CAPITAL
    notes: list[str] = field(default_factory=list)


def build_book(verdicts: list[Verdict], vols: dict[str, float], rules: RiskRules,
               current_drawdown: float = 0.0) -> Book:
    book = Book()
    if current_drawdown <= -rules.drawdown_kill:
        book.notes.append(f"KILL-SWITCH: book drawdown {current_drawdown:.1%} breached {-rules.drawdown_kill:.0%}. "
                          "No new positions; existing ones run to their stops.")
        return book
    sector_used: dict[str, float] = {}
    gross = 0.0
    for v in sorted(verdicts, key=lambda v: -v.probability_up):
        t = v.ticker
        edge = v.probability_up - 0.5
        if v.action != "BUY" or edge < rules.min_edge:
            book.rejected.append(f"{name_of(t)}: {v.action} at P(up) {v.probability_up:.0%}; no trade.")
            continue
        sigma = max(vols.get(t, 0.02), 0.005) * (v.horizon ** 0.5)
        # Kelly for a symmetric bet sized by volatility, then quartered and capped
        kelly = (2 * edge) / max(sigma * 10, 0.05)
        w = min(rules.max_position, rules.kelly_fraction * kelly)
        sec = sector_of(t)
        room_sector = rules.max_sector - sector_used.get(sec, 0.0)
        room_gross = rules.max_gross - gross
        capped = min(w, room_sector, room_gross)
        if capped <= 0.005:
            book.rejected.append(f"{name_of(t)}: limit reached ({'sector ' + sec if room_sector <= room_gross else 'gross exposure'}).")
            continue
        why = f"quarter-Kelly {rules.kelly_fraction * kelly:.1%}"
        if capped < w:
            why += f", cut to {capped:.1%} by {'sector' if room_sector < room_gross else 'gross'} limit"
        elif w == rules.max_position:
            why += f", capped at {rules.max_position:.0%} per stock"
        rupees = CAPITAL * capped
        qty = int(rupees // v.last_close) if v.last_close else 0
        if qty <= 0:
            book.rejected.append(f"{name_of(t)}: position too small for one share.")
            continue
        stop = v.last_close * (1 - rules.stop_sigma * sigma)
        book.positions.append(Position(t, sec, capped, qty * v.last_close, qty, v.last_close, stop,
                                       v.probability_up, why))
        sector_used[sec] = sector_used.get(sec, 0.0) + capped
        gross += capped
        book.cash -= qty * v.last_close
    risk = sum(p.qty * (p.entry - p.stop) for p in book.positions)
    book.notes.append(f"Gross exposure {gross:.0%}, cash ₹{book.cash:,.0f}. "
                      f"Worst case if every stop hits: −₹{risk:,.0f} ({risk / CAPITAL:.1%} of capital).")
    return book
