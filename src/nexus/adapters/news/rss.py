"""Free RSS/Atom news ingestion.

The first provider is cryptocurrency.cv's public RSS feed
(``https://cryptocurrency.cv/feed.xml``), plus free publisher RSS feeds. No
paid news API is used, and the site's disallowed ``/api/`` paths are not
scraped.
"""

from __future__ import annotations

import calendar
import html
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import feedparser
import httpx

logger = logging.getLogger(__name__)

TAG_RE = re.compile(r"<[^>]+>")
WHITESPACE_RE = re.compile(r"\s+")
DEFAULT_USER_AGENT = "NEXUS-Crypto-AI/0.1 (local research; free RSS feeds)"


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    text = html.unescape(TAG_RE.sub(" ", value))
    return WHITESPACE_RE.sub(" ", text).strip()


@dataclass(frozen=True)
class NewsEntry:
    source: str
    source_tier: str
    title: str
    url: str
    summary: str
    published_at: datetime
    collected_at: datetime


@dataclass
class FeedFetch:
    source: str
    url: str
    ok: bool
    items: list[NewsEntry] = field(default_factory=list)
    error: str | None = None
    fetched_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class NewsFetchReport:
    entries: list[NewsEntry] = field(default_factory=list)
    feeds: list[FeedFetch] = field(default_factory=list)

    @property
    def feeds_ok(self) -> int:
        return sum(1 for feed in self.feeds if feed.ok)

    @property
    def feeds_failed(self) -> int:
        return sum(1 for feed in self.feeds if not feed.ok)


def _published(entry: Any, fallback: datetime, now: datetime) -> datetime:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed = entry.get(key)
        if parsed:
            try:
                stamp = datetime.fromtimestamp(calendar.timegm(parsed), tz=UTC)
            except (TypeError, ValueError, OverflowError):
                continue
            if stamp <= now + timedelta(hours=1):
                return stamp
    raw = entry.get("published") or entry.get("updated")
    if raw:
        try:
            parsed_dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            parsed_dt = (
                parsed_dt.replace(tzinfo=UTC)
                if parsed_dt.tzinfo is None
                else parsed_dt.astimezone(UTC)
            )
            if parsed_dt <= now + timedelta(hours=1):
                return parsed_dt
        except ValueError:
            pass
    return fallback


class RSSNewsClient:
    def __init__(
        self,
        feeds: Iterable[dict[str, Any]],
        *,
        timeout: float = 20.0,
        max_items_per_feed: int = 50,
        user_agent: str = DEFAULT_USER_AGENT,
        exclude_title_patterns: Iterable[str] = (),
        raw_dir: Path | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.feeds = [dict(feed) for feed in feeds if feed.get("enabled", True)]
        self.timeout = timeout
        self.max_items_per_feed = max_items_per_feed
        self.exclude_title_patterns = [
            pattern.lower() for pattern in exclude_title_patterns if pattern
        ]
        self.raw_dir = raw_dir
        self._client = client or httpx.Client(
            timeout=timeout,
            headers={
                "User-Agent": user_agent,
                "Accept": "application/rss+xml, application/xml, text/xml, */*",
            },
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> RSSNewsClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _excluded(self, title: str) -> bool:
        lowered = title.lower()
        return any(pattern in lowered for pattern in self.exclude_title_patterns)

    def fetch_feed(self, feed: dict[str, Any]) -> FeedFetch:
        name = str(feed.get("name", "unknown"))
        url = str(feed.get("url", ""))
        tier = str(feed.get("tier", "unknown"))
        now = datetime.now(UTC)
        if not url:
            return FeedFetch(source=name, url=url, ok=False, error="missing URL")

        try:
            response = self._client.get(url)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("News feed %s failed: %s", name, exc)
            return FeedFetch(source=name, url=url, ok=False, error=str(exc))

        if self.raw_dir is not None:
            directory = self.raw_dir / "news"
            directory.mkdir(parents=True, exist_ok=True)
            stamp = now.strftime("%Y%m%dT%H%M%SZ")
            safe = re.sub(r"[^a-zA-Z0-9_-]+", "-", name).strip("-")
            (directory / f"{safe}-{stamp}.xml").write_bytes(response.content)

        parsed = feedparser.parse(response.content)
        entries: list[NewsEntry] = []
        for item in list(parsed.entries)[: self.max_items_per_feed]:
            title = clean_text(item.get("title"))
            link = str(item.get("link") or "").strip()
            if not title or not link or self._excluded(title):
                continue
            entries.append(
                NewsEntry(
                    source=name,
                    source_tier=tier,
                    title=title,
                    url=link,
                    summary=clean_text(item.get("summary"))[:1000],
                    published_at=_published(item, now, now),
                    collected_at=now,
                )
            )
        return FeedFetch(
            source=name,
            url=url,
            ok=True,
            items=entries,
            error=None if entries else "no usable entries",
        )

    def fetch_all(self) -> NewsFetchReport:
        report = NewsFetchReport()
        for feed in self.feeds:
            result = self.fetch_feed(feed)
            report.feeds.append(result)
            report.entries.extend(result.items)
        logger.info(
            "News fetch: %d feeds ok, %d failed, %d entries",
            report.feeds_ok,
            report.feeds_failed,
            len(report.entries),
        )
        return report
