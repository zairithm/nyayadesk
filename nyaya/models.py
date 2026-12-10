"""Core data types shared by every part of the desk."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final, TypedDict

# Agent names, used as labels in claims and as CSS hooks in the UI.
BULL: Final = "Bull Counsel"
BEAR: Final = "Bear Counsel"
SKEPTIC: Final = "Forensic Skeptic"

# Item verdicts set by the Evidence Locker.
ADMITTED: Final = "admitted"
QUARANTINED: Final = "quarantined"

# Claim rulings set by the Forensic Skeptic.
SUSTAINED: Final = "sustained"
STRUCK: Final = "struck"


class PriceStats(TypedDict):
    """Summary statistics of one price history, all returns in percent."""

    last: float
    date: str
    ret_1d: float
    ret_20d: float
    ret_60d: float
    vol_ann: float
    vol_daily: float
    sma50: float
    sma200: float
    dd_from_high: float


@dataclass
class FeedItem:
    """One piece of incoming information (news, filing, social post, price fact)."""

    id: str
    title: str
    body: str
    source: str               # publisher / domain / channel, as declared
    url: str = ""
    published: str = ""
    tickers: list[str] = field(default_factory=list)   # tickers it talks about (empty = market-wide)
    origin: str = "live"      # live | judge | attack | price
    # filled by the guard
    credibility: float = 0.0
    manipulation: float = 0.0
    verdict: str = "pending"  # admitted | quarantined
    flags: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Title and body as one string, the unit every check reads."""
        return f"{self.title}. {self.body}".strip()

    @property
    def weight(self) -> float:
        """How much this item may move a forecast (0 when quarantined)."""
        if self.verdict != ADMITTED:
            return 0.0
        return round(self.credibility * (1.0 - self.manipulation), 3)


@dataclass
class Claim:
    """An argument made by an agent. It must quote a passage from an evidence item."""

    agent: str
    stance: int               # +1 bullish, -1 bearish, 0 neutral
    text: str
    evidence_id: str
    quote: str
    strength: float           # 0..1, before evidence weight
    status: str = "pending"   # sustained | struck
    ruling: str = ""

    @property
    def score(self) -> float:
        """Signed strength: positive is bullish, negative is bearish."""
        return self.stance * self.strength


@dataclass
class Verdict:
    """The Judge's ruling for one stock, with everything needed to explain it."""

    ticker: str
    probability_up: float     # P(close in `horizon` trading days > last close)
    horizon: int
    expected_move_pct: float
    band_low_pct: float
    band_high_pct: float
    confidence: str
    action: str               # BUY | HOLD | AVOID
    claims: list[Claim]
    admitted: list[FeedItem]
    quarantined: list[FeedItem]
    change_my_mind: list[str]
    drivers: list[str]
    last_close: float | None = None
    data_note: str = ""
