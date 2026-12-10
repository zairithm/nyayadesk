from nyaya.models import Verdict
from nyaya.portfolio import CAPITAL, RiskRules, build_book


def _v(t, p, action="BUY", price=1000.0):
    return Verdict(t, p, 5, 1.0, -3.0, 4.0, "High", action, [], [], [], [], [], last_close=price)


def test_position_and_sector_caps():
    vs = [_v("HDFCBANK.NS", 0.75), _v("ICICIBANK.NS", 0.74), _v("BAJFINANCE.NS", 0.73)]
    rules = RiskRules(max_position=0.10, max_sector=0.15)
    book = build_book(vs, {v.ticker: 0.01 for v in vs}, rules)
    assert all(p.weight <= 0.10 + 1e-9 for p in book.positions)
    banks = sum(p.weight for p in book.positions if p.sector == "Banks")
    assert banks <= 0.15 + 1e-9
    assert book.cash >= 0


def test_hold_and_avoid_are_not_traded():
    book = build_book([_v("TCS.NS", 0.5, "HOLD"), _v("INFY.NS", 0.3, "AVOID")], {}, RiskRules())
    assert not book.positions
    assert len(book.rejected) == 2


def test_kill_switch_blocks_new_trades():
    book = build_book([_v("TCS.NS", 0.75)], {"TCS.NS": 0.01}, RiskRules(drawdown_kill=0.08), current_drawdown=-0.10)
    assert not book.positions
    assert book.notes[0].startswith("KILL")


def test_worst_case_loss_reported():
    book = build_book([_v("TCS.NS", 0.75)], {"TCS.NS": 0.01}, RiskRules())
    assert book.positions
    assert "Worst case" in book.notes[-1]
    assert book.positions[0].stop < book.positions[0].entry
    assert sum(p.rupees for p in book.positions) <= CAPITAL * 0.70
