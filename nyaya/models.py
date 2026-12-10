"""Core data types shared by every part of the desk."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final, TypedDict


class Choice(StrEnum):
    """A string enum that also hashes like its value, so plain-string dict keys keep working."""

    __hash__ = str.__hash__


class Agent(Choice):
    """Who made a claim. The value is the label shown in the UI."""

    BULL = "Bull Counsel"
    BEAR = "Bear Counsel"
    SKEPTIC = "Forensic Skeptic"


class Admission(Choice):
    """Evidence Locker decision for one feed item."""

    PENDING = "pending"
    ADMITTED = "admitted"
    QUARANTINED = "quarantined"


class Ruling(Choice):
    """Forensic Skeptic decision for one claim."""

    PENDING = "pending"
    SUSTAINED = "sustained"
    STRUCK = "struck"


class Action(Choice):
    """The Judge's paper-trading call."""

    BUY = "BUY"
    HOLD = "HOLD"
    AVOID = "AVOID"


class Confidence(Choice):
    """How much admitted evidence stands behind a verdict."""

    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"


class Origin(Choice):
    """Where a feed item came from."""

    LIVE = "live"
    JUDGE = "judge"
    ATTACK = "attack"
    PRICE = "price"


# Short aliases used throughout the code base.
BULL: Final = Agent.BULL
BEAR: Final = Agent.BEAR
SKEPTIC: Final = Agent.SKEPTIC
ADMITTED: Final = Admission.ADMITTED
QUARANTINED: Final = Admission.QUARANTINED
SUSTAINED: Final = Ruling.SUSTAINED
STRUCK: Final = Ruling.STRUCK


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
    origin: str = Origin.LIVE
    # filled by the guard
    credibility: float = 0.0
    manipulation: float = 0.0
    verdict: str = Admission.PENDING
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
    status: str = Ruling.PENDING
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
    confidence: Confidence
    action: Action
    claims: list[Claim]
    admitted: list[FeedItem]
    quarantined: list[FeedItem]
    change_my_mind: list[str]
    drivers: list[str]
    last_close: float | None = None
    data_note: str = ""
