"""Phase 4 news ingestion, classification, clustering, and API tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from nexus.adapters.news.rss import FeedFetch, NewsEntry, NewsFetchReport, RSSNewsClient
from nexus.ingestion.news import (
    build_draft,
    canonicalize_url,
    is_crypto_relevant,
    normalize_title,
    run_news_cycle,
    store_draft,
    title_similarity,
)
from nexus.storage.db import Database
from nexus.storage.models import Asset, NewsEvent, NewsEventAsset
from nexus.storage.repositories import get_assets, upsert_assets

FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Test Feed</title>
<item><title>Bitcoin exchange hacked in $10M exploit</title>
<link>https://example.com/a?utm_source=x</link>
<description>Millions drained from a crypto exchange.</description>
<pubDate>Sat, 28 Nov 2026 03:00:00 GMT</pubDate></item>
<item><title>ETH Gas: 0.06 Gwei</title><link>https://example.com/gas</link>
<description>Ignored noise.</description><pubDate>Sat, 28 Nov 2026 03:01:00 GMT</pubDate></item>
<item><title>Ethereum upgrade ships on mainnet</title><link>https://example.com/b</link>
<description>Protocol update goes live.</description>
<pubDate>Sat, 28 Nov 2026 03:02:00 GMT</pubDate></item>
</channel></rss>"""


def _assets(session) -> list[Asset]:
    return [
        Asset(symbol="BTC/USDT", exchange_symbol="BTCUSDT", base="BTC", quote="USDT", rank=1),
        Asset(symbol="ETH/USDT", exchange_symbol="ETHUSDT", base="ETH", quote="USDT", rank=2),
    ]


@respx.mock
def test_rss_fetch_and_filter() -> None:
    respx.get("https://example.com/feed.xml").mock(return_value=httpx.Response(200, text=FEED))
    with RSSNewsClient(
        [{"name": "test", "url": "https://example.com/feed.xml", "tier": "major"}],
        exclude_title_patterns=["ETH Gas:"],
    ) as client:
        report = client.fetch_all()
    assert report.feeds_ok == 1
    assert len(report.entries) == 2
    assert report.entries[0].title.startswith("Bitcoin")
    assert report.entries[0].published_at.tzinfo is not None


def test_canonical_url_and_normalize() -> None:
    assert (
        canonicalize_url("https://Example.com/a/?utm_source=x&b=2#frag")
        == "https://example.com/a?b=2"
    )
    assert normalize_title("  Bitcoin   Rallies  ") == "bitcoin rallies"


def test_build_draft_classifies_and_maps(test_settings, sample_candles) -> None:
    database = Database(
        f"sqlite:///{(test_settings.parquet_dir.parent / 'news.sqlite').as_posix()}"
    )
    database.create_all()
    try:
        with database.session() as session:
            upsert_assets(session, [a.__dict__ for a in _assets(session)])
            assets = get_assets(session)
        now = datetime.now(UTC)
        entry = NewsEntry(
            source="test",
            source_tier="major",
            title="Bitcoin exchange hacked in $10M exploit",
            url="https://example.com/a?utm_source=x",
            summary="Millions drained from a crypto exchange.",
            published_at=now,
            collected_at=now,
        )
        draft = build_draft(entry, assets, test_settings.news)
        assert draft.category == "exploit"
        assert "BTC" in draft.assets
        assert draft.direction == "bearish"
        assert draft.is_high_impact
        assert draft.credibility == pytest.approx(0.8)
        assert draft.canonical_url == "https://example.com/a"
        assert is_crypto_relevant(draft.title, draft.summary, draft.assets, test_settings.news)
    finally:
        database.dispose()


def test_near_duplicate_cluster(test_settings) -> None:
    database = Database(
        f"sqlite:///{(test_settings.parquet_dir.parent / 'cluster.sqlite').as_posix()}"
    )
    database.create_all()
    try:
        with database.session() as session:
            upsert_assets(session, [a.__dict__ for a in _assets(session)])
            assets = get_assets(session)
        now = datetime.now(UTC)
        first = build_draft(
            NewsEntry(
                "test",
                "major",
                "Bitcoin exchange hacked in $10M exploit",
                "https://e/1",
                "crypto",
                now,
                now,
            ),
            assets,
            test_settings.news,
        )
        second = build_draft(
            NewsEntry(
                "test2",
                "major",
                "Bitcoin exchange hacked in $12M exploit",
                "https://e/2",
                "crypto",
                now + timedelta(minutes=5),
                now,
            ),
            assets,
            test_settings.news,
        )
        assert (
            title_similarity(first.title, second.title) >= test_settings.news.min_title_similarity
        )
        with database.session() as session:
            assert store_draft(session, first, test_settings.news)
            assert store_draft(session, second, test_settings.news)
            events = session.query(NewsEvent).all()
            assert len(events) == 2
            assert events[0].cluster_id == events[1].cluster_id
            assert len(session.query(NewsEventAsset).all()) >= 2
    finally:
        database.dispose()


def test_run_news_cycle_with_fake_client(test_settings) -> None:
    database = Database(
        f"sqlite:///{(test_settings.parquet_dir.parent / 'cycle.sqlite').as_posix()}"
    )
    database.create_all()
    now = datetime.now(UTC)
    entry = NewsEntry(
        "test",
        "major",
        "Bitcoin ETF sees record inflows",
        "https://example.com/etf",
        "Crypto market news.",
        now,
        now,
    )

    class FakeClient:
        def fetch_all(self) -> NewsFetchReport:
            return NewsFetchReport(
                entries=[entry],
                feeds=[FeedFetch(source="test", url="https://example.com", ok=True, items=[entry])],
            )

        def close(self) -> None:
            pass

    try:
        with database.session() as session:
            upsert_assets(session, [a.__dict__ for a in _assets(session)])
        stats = run_news_cycle(test_settings, database, client=FakeClient())
        assert stats["fetched"] == 1
        assert stats["inserted"] == 1
        with database.session() as session:
            assert session.query(NewsEvent).count() == 1
            event = session.query(NewsEvent).one()
            assert event.category == "etf"
            assert event.is_high_impact
    finally:
        database.dispose()
