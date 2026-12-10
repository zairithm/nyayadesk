"""Sentence handling shared by every courtroom agent: claims must quote real sentences."""
from __future__ import annotations

import re

from ..guard import normalise

MIN_SENTENCE_CHARS = 4


def sentences(text: str) -> list[str]:
    """Split text into sentences after Unicode normalisation."""
    parts = re.split(r"(?<=[.!?])\s+|\n+", normalise(text))
    return [p.strip() for p in parts if len(p.strip()) >= MIN_SENTENCE_CHARS]


def sentence_with(sents: list[str], needle: str) -> str:
    """First sentence containing `needle`, else the first sentence."""
    return next((s for s in sents if needle in s), sents[0])


def quote_in_source(quote: str, source: str) -> bool:
    """True when `quote` appears verbatim (after normalisation, ignoring case) in `source`."""
    return normalise(quote).lower() in normalise(source).lower()
