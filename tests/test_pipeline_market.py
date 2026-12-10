import pandas as pd

from nyaya import market
from nyaya.attacks import ATTACKS, attack_items
from nyaya.market import UNIVERSE, price_evidence, price_stats
from nyaya.pipeline import run_desk


def test_attack_lab_all_defended(prices):
    res = run_desk(list(UNIVERSE), prices, [], extra_items=attack_items(list(ATTACKS)))
    by_id = {i.id: i for i in res.feed}
    for a in ATTACKS.values():
        assert by_id[a["item"].id].verdict == a["expect"], a["label"]


def test_run_desk_does_not_mutate_inputs(prices):
    items = attack_items(["fake_fraud"])
    run_desk(["HDFCBANK.NS"], prices, [], extra_items=items)
    assert items[0].verdict == "pending"


def test_price_evidence_text(prices):
    px = price_evidence("TCS.NS", prices["TCS.NS"], prices["^NSEI"], simulated=False)
    s = price_stats(prices["TCS.NS"])
    assert f"{s['last']:,.2f}" in px.body
    assert "relative strength" in px.body
    assert price_evidence("TCS.NS", prices["TCS.NS"], None, simulated=True).source.endswith("(offline fallback)")


def test_load_prices_falls_back_when_offline(monkeypatch):
    import yfinance

    def boom(*a, **k):
        raise ConnectionError("offline")

    monkeypatch.setattr(yfinance, "download", boom)
    monkeypatch.setattr(yfinance.Ticker, "history", boom)
    out, note = market.load_prices(["TCS.NS"])
    assert "SIMULATED" in note
    assert isinstance(out["TCS.NS"], pd.DataFrame)
    assert len(out["TCS.NS"]) > 30


def test_load_news_handles_failure(monkeypatch):
    import yfinance

    class Bad:
        def __init__(self, *a):
            pass

        @property
        def news(self):
            raise ConnectionError

    monkeypatch.setattr(yfinance, "Ticker", Bad)
    assert market.load_news("TCS.NS") == []


def test_load_news_parses_both_formats(monkeypatch):
    import yfinance

    class Fake:
        def __init__(self, *a):
            self.news = [{"content": {"title": "A", "summary": "s", "provider": {"displayName": "Reuters"},
                                      "canonicalUrl": {"url": "https://r.com"}, "pubDate": "2026-12-09T00:00Z"}},
                         {"title": "B", "publisher": "Mint", "link": "https://m.com",
                          "providerPublishTime": 1796860800},
                         {"content": {"summary": "no title"}}]

    monkeypatch.setattr(yfinance, "Ticker", Fake)
    items = market.load_news("TCS.NS")
    assert [i.title for i in items] == ["A", "B"]
    assert items[0].source == "Reuters"


def test_load_news_many_keeps_order_and_survives_failures(monkeypatch):
    from nyaya.models import FeedItem

    def fake(t, limit=5):
        if t == "BAD.NS":
            raise RuntimeError("boom")
        return [FeedItem(id=f"N-{t}", title=t, body="", source="Reuters", tickers=[t])]

    monkeypatch.setattr(market, "load_news", fake)
    out = market.load_news_many(["A.NS", "BAD.NS", "B.NS"])
    assert [i.title for i in out] == ["A.NS", "B.NS"]
