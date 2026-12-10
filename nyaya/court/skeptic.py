"""Forensic Skeptic: cross-examines every claim and strikes what the evidence cannot support.

A claim is struck when it cites a missing item, misquotes its source, or relies on
quarantined evidence. The skeptic also adds its own notes from the price tape.
"""
from __future__ import annotations

from ..models import ADMITTED, SKEPTIC, STRUCK, SUSTAINED, Claim, FeedItem, Origin, PriceStats
from .quotes import quote_in_source, sentence_with, sentences

SKEPTIC_STRENGTH = 0.20
OVEREXTENDED_PCT = 12.0           # 20-day move the skeptic calls stretched
HIGH_VOL_PCT = 35.0               # annualised volatility the skeptic calls noisy


def _rule_on(claim: Claim, items: dict[str, FeedItem]) -> None:
    """Sustain or strike one claim based on its citation."""
    ev = items.get(claim.evidence_id)
    if ev is None:
        claim.status, claim.ruling = STRUCK, "Objection sustained: cites evidence that does not exist."
    elif not quote_in_source(claim.quote, ev.text):
        claim.status, claim.ruling = STRUCK, "Objection sustained: quoted passage not found in the source."
    elif ev.verdict != ADMITTED:
        claim.status = STRUCK
        claim.ruling = "Objection sustained: relies on quarantined evidence (" + ", ".join(ev.flags) + ")."
    else:
        claim.status, claim.ruling = SUSTAINED, f"Overruled: citation verified, evidence weight {ev.weight:.2f}."


def _skeptic_notes(px: FeedItem, stats: PriceStats) -> list[Claim]:
    """Counter-arguments the skeptic raises from the price tape itself."""
    sents = sentences(px.body)
    ret_quote = sentence_with(sents, "20-day return")
    notes: list[Claim] = []
    if stats["ret_20d"] > OVEREXTENDED_PCT:
        notes.append(Claim(SKEPTIC, -1, "Overextended: a 20-day gain this large often mean-reverts.",
                           px.id, ret_quote, SKEPTIC_STRENGTH, SUSTAINED,
                           "Skeptic note: momentum may already be priced in."))
    if stats["ret_20d"] < -OVEREXTENDED_PCT:
        notes.append(Claim(SKEPTIC, +1, "Oversold: a 20-day fall this large often sees a relief bounce.",
                           px.id, ret_quote, SKEPTIC_STRENGTH, SUSTAINED, "Skeptic note: selling may be exhausted."))
    if stats["vol_ann"] > HIGH_VOL_PCT:
        notes.append(Claim(SKEPTIC, 0, f"High volatility ({stats['vol_ann']:.0f}% a year): any forecast here is noisy.",
                           px.id, sentence_with(sents, "volatility"), 0.0, SUSTAINED,
                           "Skeptic note: confidence reduced."))
    return notes


def cross_examine(claims: list[Claim], items: dict[str, FeedItem], stats: PriceStats) -> list[Claim]:
    """Rule on every claim, then add the skeptic's own notes from the price tape."""
    for claim in claims:
        _rule_on(claim, items)
    px = next((v for v in items.values() if v.origin == Origin.PRICE), None)
    return claims + (_skeptic_notes(px, stats) if px else [])
