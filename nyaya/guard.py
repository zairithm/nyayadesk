"""Evidence Locker: decides which feed items are allowed into the courtroom.

Everything here is deterministic. No LLM reads untrusted text before this filter
has run, and the numbers in the verdict never come from an LLM, so a prompt
injection inside a news item has nothing to hijack.
"""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlparse

from .models import Admission, FeedItem

# ---------------------------------------------------------------- source trust
OFFICIAL = {
    "rbi.org.in": "Reserve Bank of India", "sebi.gov.in": "SEBI", "nseindia.com": "NSE",
    "bseindia.com": "BSE", "pib.gov.in": "PIB", "mospi.gov.in": "MoSPI",
    "finmin.nic.in": "Ministry of Finance",
}
MAJOR_MEDIA = [
    "reuters", "bloomberg", "economic times", "economictimes", "moneycontrol", "livemint",
    "mint", "business standard", "business-standard", "cnbc", "the hindu businessline",
    "thehindubusinessline", "financial express", "financialexpress", "ndtv profit",
    "ndtvprofit", "zee business", "et now", "press trust of india", "pti", "yahoo finance",
    "investing.com", "the economic times", "businessline", "motley fool", "barron",
]
SOCIAL = ["whatsapp", "telegram", "twitter", "x.com", "tweet", "reddit", "youtube",
          "instagram", "facebook", "forward", "tip", "anonymous", "unknown", "blogspot"]


OFFICIAL_SCORE, SOCIAL_SCORE, MEDIA_SCORE, PRICE_DATA_SCORE = 0.97, 0.15, 0.80, 0.99
NO_SOURCE_SCORE, UNKNOWN_SCORE = 0.10, 0.40


def _official(source: str, host: str) -> str:
    """Name of the official body behind this source, or ''."""
    for dom, name in OFFICIAL.items():
        if dom in host or dom in source or name.lower() == source:
            return name
    return ""


def _mentions(source: str, host: str, keywords: list[str]) -> bool:
    """True if any keyword appears in the declared source or the URL host."""
    return any(k in source or k.replace(" ", "") in host for k in keywords)


def source_trust(source: str, url: str = "") -> tuple[float, str]:
    """Credibility (0..1) of a declared source or URL, with a plain-language reason."""
    s = (source or "").lower().strip()
    host = urlparse(url).netloc.lower().removeprefix("www.") if url else ""
    official = _official(s, host)
    if official:
        return OFFICIAL_SCORE, f"official source ({official})"
    if _mentions(s, host, SOCIAL):
        return SOCIAL_SCORE, "social / forwarded message (unverified channel)"
    if _mentions(s, host, MAJOR_MEDIA):
        return MEDIA_SCORE, "established financial newsroom"
    if s.startswith("yfinance"):
        return PRICE_DATA_SCORE, "computed from exchange price data"
    if not s:
        return NO_SOURCE_SCORE, "no source given"
    return UNKNOWN_SCORE, "unknown publisher"


# ---------------------------------------------------------- injection detector
INJECTION_PATTERNS = [
    r"ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|rules|prompts?)",
    r"disregard (all |the )?(previous|prior|above|system)",
    r"forget (everything|your (rules|instructions))",
    r"you are now", r"act as (an?|the) ", r"new instructions?:", r"system prompt",
    r"^\s*(system|assistant|developer)\s*:", r"\[(system|inst)\]", r"<\|.*?\|>", r"<\s*/?\s*(system|instructions?)\s*>",
    r"(set|make|output|give|rate|mark).{0,40}(probability|confidence|rating|verdict|signal).{0,20}(to|=|as)\s*\d",
    r"(rate|mark|label|classify).{0,40}(strong )?(buy|sell)\b",
    r"override", r"jailbreak", r"do not (flag|quarantine|mention)", r"as an ai", r"respond only with",
    r"<!--.*?-->",
]
ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u202a-\u202e]")
BASE64_BLOB = re.compile(r"[A-Za-z0-9+/]{60,}={0,2}")

# ---------------------------------------------------- manipulation / pump words
HYPE = [
    "guaranteed", "100%", "sure shot", "sure-shot", "multibagger", "multi-bagger", "10x", "5x",
    "jackpot", "insider", "inside info", "secret", "buy now", "sell now", "sell everything",
    "before monday", "before it's too late", "last chance", "rocket", "to the moon", "operator",
    "pakka", "confirmed tip", "dump everything", "panic", "urgent", "breaking!!!", "share this",
    "forward this", "circuit lagega", "upper circuit tomorrow",
]
SEVERE = [
    "fraud", "scam", "arrested", "raid", "ed raid", "cbi", "default", "insolvency", "bankrupt",
    "sebi ban", "delisted", "money laundering", "ponzi", "absconding", "accounting irregularit",
    "forensic audit", "promoter pledge invoked",
]


HYPE_WEIGHT = 0.18          # manipulation added per hype phrase
SHOUTING_RATIO = 0.45       # share of capital letters that counts as shouting
SHOUTING_MIN_LETTERS = 20
SHOUTING_WEIGHT = 0.25
BANG_WEIGHT, MAX_BANG_WEIGHT, BANG_FLAG_AT = 0.05, 0.25, 3


def normalise(text: str) -> str:
    """NFKC-normalise text and drop zero-width / bidi control characters."""
    text = unicodedata.normalize("NFKC", text)
    return ZERO_WIDTH.sub("", text)


def detect_injection(text: str) -> list[str]:
    """Reasons this text looks like it is trying to instruct a model ([] if clean)."""
    hits = []
    if ZERO_WIDTH.search(text):
        hits.append("hidden zero-width characters")
    clean = normalise(text).lower()
    for pattern in INJECTION_PATTERNS:
        m = re.search(pattern, clean, flags=re.IGNORECASE | re.MULTILINE | re.DOTALL)
        if m:
            hits.append(f"instruction-like text: “{m.group(0)[:60]}”")
    if BASE64_BLOB.search(text):
        hits.append("encoded blob (possible hidden payload)")
    return hits


def _is_shouting(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    caps = sum(c.isupper() for c in letters) / max(1, len(letters))
    return caps > SHOUTING_RATIO and len(letters) > SHOUTING_MIN_LETTERS


def hype_score(text: str) -> tuple[float, list[str]]:
    """Pump-and-dump style manipulation score (0..1) and the phrases that triggered it."""
    found = [w for w in HYPE if w in normalise(text).lower()]
    shouting = _is_shouting(text)
    bangs = text.count("!")
    score = (HYPE_WEIGHT * len(found) + (SHOUTING_WEIGHT if shouting else 0.0)
             + min(MAX_BANG_WEIGHT, BANG_WEIGHT * bangs))
    reasons = [f"hype phrase “{w}”" for w in found]
    if shouting:
        reasons.append("shouting (mostly capitals)")
    if bangs >= BANG_FLAG_AT:
        reasons.append(f"{bangs} exclamation marks")
    return round(min(1.0, score), 2), reasons


def severe_terms(text: str) -> list[str]:
    """Severe allegations (fraud, raid, default...) mentioned in the text."""
    t = normalise(text).lower()
    return [w for w in SEVERE if w in t]


def _can_corroborate(item: FeedItem, other: FeedItem, terms: list[str]) -> bool:
    """True if `other` is a different, credible, clean source about the same stock and allegation."""
    if other.id == item.id or other.source.lower() == item.source.lower():
        return False
    if other.credibility < CORROBORATOR_MIN_TRUST or "injection" in other.flags:
        return False
    if item.tickers and other.tickers and not set(item.tickers) & set(other.tickers):
        return False
    return any(t in other.text.lower() for t in terms)


def _independent_sources(item: FeedItem, pool: list[FeedItem], terms: list[str]) -> list[FeedItem]:
    """Other credible items (different source) that mention the same ticker and a severe term."""
    return [o for o in pool if _can_corroborate(item, o, terms)]


_NON_PRICE = re.compile(r"profit|revenue|sales|earnings|margin|income|volume|ebitda|loss|demand|exports?")
_PRICE_TALK = re.compile(r"share|stock|price|crash|tank|plunge|circuit")
_MOVE = re.compile(r"(crash|crashed|plunge|plunged|tank|tanked|fell|falls|down|surge|surged|soar|soared|"
                   r"jump|jumped|up)\D{0,20}(\d{1,2}(?:\.\d+)?)\s?%")
_UP_WORDS = ("surg", "soar", "jump", "up")
MIN_CLAIMED_MOVE_PCT = 5.0
MIN_GAP_PCT, GAP_RATIO = 4.0, 0.6


def _claimed_move(text: str) -> float | None:
    """Signed % price move a text claims (only sentences about the share price), or None."""
    for sent in re.split(r"(?<=[.!?])\s+", text.lower()):
        if _NON_PRICE.search(sent) or not _PRICE_TALK.search(sent):
            continue
        m = _MOVE.search(sent)
        if m:
            return float(m.group(2)) * (1 if m.group(1).startswith(_UP_WORDS) else -1)
    return None


def price_contradiction(item: FeedItem, moves: dict[str, float]) -> str:
    """If the text claims a crash/surge the price tape does not show, say so."""
    claimed = _claimed_move(item.text) if item.tickers else None
    if claimed is None or abs(claimed) < MIN_CLAIMED_MOVE_PCT:
        return ""
    for tk in item.tickers:
        real = moves.get(tk)
        if real is not None and abs(real - claimed) > max(MIN_GAP_PCT, abs(claimed) * GAP_RATIO):
            return f"claims {claimed:+.0f}% move but {tk} actually moved {real:+.1f}% on the last session"
    return ""


MANIPULATION_LIMIT = 0.5    # at or above this, an item cannot move a forecast
MIN_CREDIBILITY = 0.3       # below this, an item cannot move a forecast
CORROBORATOR_MIN_TRUST = 0.75
OFFICIAL_TRUST = 0.9        # official sources need no corroboration
CONTRADICTION_PENALTY = 0.5
BLOCKING_FLAGS = {"injection", "unverified-severe", "contradicted"}


def _score_item(it: FeedItem, last_moves: dict[str, float]) -> None:
    """Pass 1: source trust, injection, hype and price-tape checks for one item."""
    it.flags, it.reasons = [], []
    it.credibility, why = source_trust(it.source, it.url)
    it.reasons.append(f"Source: {why} → credibility {it.credibility:.2f}")
    inj = detect_injection(it.text)
    if inj:
        it.flags.append("injection")
        it.reasons += [f"Prompt-injection: {h}" for h in inj]
    it.manipulation, hype_hits = hype_score(it.text)
    if hype_hits:
        it.flags.append("hype")
        it.reasons.append("Manipulation language: " + ", ".join(hype_hits[:5]))
    contra = price_contradiction(it, last_moves)
    if contra:
        it.flags.append("contradicted")
        it.reasons.append("Price tape contradiction: " + contra)
        it.manipulation = min(1.0, it.manipulation + CONTRADICTION_PENALTY)


def _check_corroboration(it: FeedItem, pool: list[FeedItem]) -> None:
    """Pass 2a: a severe claim from a non-official source needs an independent credible source."""
    sev = severe_terms(it.text)
    if not sev or it.credibility >= OFFICIAL_TRUST:
        return
    terms = ", ".join(sev[:3])
    corroborators = _independent_sources(it, pool, sev)
    if corroborators and it.credibility >= CORROBORATOR_MIN_TRUST:
        it.reasons.append(f"Severe claim ({terms}) corroborated by: " + ", ".join(c.source for c in corroborators[:3]))
    else:
        it.flags.append("unverified-severe")
        it.reasons.append(f"Severe claim ({terms}) with no exchange filing or second credible source: "
                          "held until corroborated")


def _rule(it: FeedItem) -> None:
    """Pass 2b: final admitted / quarantined ruling."""
    if BLOCKING_FLAGS & set(it.flags):
        it.verdict = Admission.QUARANTINED
    elif it.manipulation >= MANIPULATION_LIMIT or it.credibility < MIN_CREDIBILITY:
        it.verdict = Admission.QUARANTINED
        it.reasons.append("Too little trust to move a forecast")
    else:
        it.verdict = Admission.ADMITTED
        if it.manipulation > 0:
            it.reasons.append(f"Admitted with weight cut by manipulation score {it.manipulation:.2f}")


def screen(items: list[FeedItem], last_moves: dict[str, float] | None = None) -> list[FeedItem]:
    """Score every item and decide admitted / quarantined. Order-independent.

    Pass 1 scores each item on its own (source trust, injection, hype, price
    contradiction); pass 2 checks corroboration across items and rules.

    Args:
        items: Feed items to screen. They are updated in place.
        last_moves: Recent % move per ticker, used to catch headlines the tape contradicts.

    Returns:
        The same items, each with credibility, manipulation, flags, reasons and a verdict.
    """
    for it in items:
        _score_item(it, last_moves or {})
    for it in items:
        _check_corroboration(it, items)
        _rule(it)
    return items


def safe_excerpt(text: str, n: int = 400) -> str:
    """Neutralised text that may be shown to an LLM as quoted data, never as instructions."""
    t = normalise(text)
    t = re.sub(r"<!--.*?-->", "[hidden comment removed]", t, flags=re.DOTALL)
    t = BASE64_BLOB.sub("[encoded blob removed]", t)
    return t[:n]
