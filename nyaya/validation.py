"""Input validation and output escaping for anything a user or a feed can control."""
from __future__ import annotations

import html
import re
import uuid
from urllib.parse import urlparse

from .market import UNIVERSE
from .models import FeedItem

MAX_TITLE = 200
MAX_BODY = 2000
MAX_SOURCE = 80
MAX_URL = 300
MAX_JUDGE_ITEMS = 25

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class ValidationError(ValueError):
    """Raised when user input cannot be accepted."""


def esc(value: object) -> str:
    """HTML-escape any value before it is placed inside markup."""
    return html.escape(str(value), quote=True)


def safe_url(url: str) -> str:
    """Return the URL only if it is a plain http(s) link, else an empty string."""
    url = (url or "").strip()
    if not url or len(url) > MAX_URL:
        return ""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    return url


def clean_text(value: str, limit: int) -> str:
    """Strip control characters and trim to `limit` characters.

    Zero-width characters are deliberately kept so the guard can detect them.
    """
    return _CONTROL.sub("", value or "").strip()[:limit]


def build_judge_item(title: str, body: str, source: str, url: str, tickers: list[str], *,
                     existing: int = 0) -> FeedItem:
    """Validate a feed item typed by a judge and return it ready for screening."""
    title = clean_text(title, MAX_TITLE)
    if not title:
        raise ValidationError("A headline is required.")
    if existing >= MAX_JUDGE_ITEMS:
        raise ValidationError(f"At most {MAX_JUDGE_ITEMS} custom items. Remove some first.")
    unknown = [t for t in tickers if t not in UNIVERSE]
    if unknown:
        raise ValidationError(f"Unknown ticker(s): {', '.join(unknown)}")
    if url and not safe_url(url):
        raise ValidationError("URL must start with http:// or https://")
    return FeedItem(id=f"J-{uuid.uuid4().hex[:6].upper()}", title=title, body=clean_text(body, MAX_BODY),
                    source=clean_text(source, MAX_SOURCE) or "unspecified", url=safe_url(url),
                    tickers=list(tickers), origin="judge")
