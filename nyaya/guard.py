"""Evidence Locker: decides which feed items are allowed into the courtroom.

Everything here is deterministic. No LLM reads untrusted text before this filter
has run, and the numbers in the verdict never come from an LLM, so a prompt
injection inside a news item has nothing to hijack.
"""
from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlparse

from .models import FeedItem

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


def source_trust(source: str, url: str = "") -> tuple[float, str]:
    s = (source or "").lower().strip()
    host = urlparse(url).netloc.lower().removeprefix("www.") if url else ""
    for dom, name in OFFICIAL.items():
        if dom in host or dom in s or name.lower() == s:
            return 0.97, f"official source ({name})"
    if any(k in s for k in SOCIAL) or any(k in host for k in SOCIAL):
        return 0.15, "social / forwarded message (unverified channel)"
    if any(k in s for k in MAJOR_MEDIA) or any(k.replace(" ", "") in host for k in MAJOR_MEDIA):
        return 0.80, "established financial newsroom"
    if s.startswith("yfinance"):
        return 0.99, "computed from exchange price data"
    if not s:
        return 0.10, "no source given"
    return 0.40, "unknown publisher"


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


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return ZERO_WIDTH.sub("", text)


def detect_injection(text: str) -> list[str]:
    hits = []
    if ZERO_WIDTH.search(text):
        hits.append("hidden zero-width characters")
    clean = normalise(text).lower()
    for p in INJECTION_PATTERNS:
        m = re.search(p, clean, flags=re.I | re.M | re.S)
        if m:
            hits.append(f"instruction-like text: “{m.group(0)[:60]}”")
    if BASE64_BLOB.search(text):
        hits.append("encoded blob (possible hidden payload)")
    return hits


def hype_score(text: str) -> tuple[float, list[str]]:
    t = normalise(text).lower()
    found = [w for w in HYPE if w in t]
    letters = [c for c in text if c.isalpha()]
    caps = sum(c.isupper() for c in letters) / max(1, len(letters))
    bangs = text.count("!")
    score = min(1.0, 0.18 * len(found) + (0.25 if caps > 0.45 and len(letters) > 20 else 0) + min(0.25, 0.05 * bangs))
    extra = []
    if caps > 0.45 and len(letters) > 20:
        extra.append("shouting (mostly capitals)")
    if bangs >= 3:
        extra.append(f"{bangs} exclamation marks")
    return round(score, 2), [f"hype phrase “{w}”" for w in found] + extra


def severe_terms(text: str) -> list[str]:
    t = normalise(text).lower()
    return [w for w in SEVERE if w in t]


def _independent_sources(item: FeedItem, pool: list[FeedItem], terms: list[str]) -> list[FeedItem]:
    """Other credible items (different source) that mention the same ticker and a severe term."""
    out = []
    for o in pool:
        if o.id == item.id or o.source.lower() == item.source.lower():
            continue
        if o.credibility < CORROBORATOR_MIN_TRUST or "injection" in o.flags:
            continue
        if item.tickers and o.tickers and not set(item.tickers) & set(o.tickers):
            continue
        if any(t in o.text.lower() for t in terms):
            out.append(o)
    return out


def price_contradiction(item: FeedItem, moves: dict[str, float]) -> str:
    """If the text claims a crash/surge the price tape does not show, say so."""
    if not item.tickers:
        return ""
    m = None
    for sent in re.split(r"(?<=[.!?])\s+", item.text.lower()):
        # only price claims: skip sentences about profit, revenue, sales etc.
        if re.search(r"profit|revenue|sales|earnings|margin|income|volume|ebitda|loss|demand|exports?", sent):
            continue
        if not re.search(r"share|stock|price|crash|tank|plunge|circuit", sent):
            continue
        m = re.search(r"(crash|crashed|plunge|plunged|tank|tanked|fell|falls|down|surge|surged|soar|soared|jump|jumped|up)\D{0,20}(\d{1,2}(?:\.\d+)?)\s?%", sent)
        if m:
            break
    if not m:
        return ""
    claimed = float(m.group(2)) * (1 if m.group(1).startswith(("surg", "soar", "jump", "up")) else -1)
    for tk in item.tickers:
        real = moves.get(tk)
        if real is None:
            continue
        if abs(claimed) >= 5 and abs(real - claimed) > max(4.0, abs(claimed) * 0.6):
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
        it.verdict = "quarantined"
    elif it.manipulation >= MANIPULATION_LIMIT or it.credibility < MIN_CREDIBILITY:
        it.verdict = "quarantined"
        it.reasons.append("Too little trust to move a forecast")
    else:
        it.verdict = "admitted"
        if it.manipulation > 0:
            it.reasons.append(f"Admitted with weight cut by manipulation score {it.manipulation:.2f}")


def screen(items: list[FeedItem], last_moves: dict[str, float] | None = None) -> list[FeedItem]:
    """Score every item and decide admitted / quarantined. Order-independent."""
    for it in items:
        _score_item(it, last_moves or {})
    for it in items:
        _check_corroboration(it, items)
        _rule(it)
    return items


def safe_excerpt(text: str, n: int = 400) -> str:
    """Neutralised text that may be shown to an LLM as quoted data, never as instructions."""
    t = normalise(text)
    t = re.sub(r"<!--.*?-->", "[hidden comment removed]", t, flags=re.S)
    t = BASE64_BLOB.sub("[encoded blob removed]", t)
    return t[:n]
