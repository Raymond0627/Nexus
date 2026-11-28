"""News normalization, deduplication, asset mapping, taxonomy, and storage."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.adapters.news.rss import NewsEntry, NewsFetchReport, RSSNewsClient
from nexus.core.settings import NewsConfig, Settings
from nexus.storage.db import Database
from nexus.storage.models import (
    Asset,
    NewsCluster,
    NewsEvent,
    NewsEventAsset,
)
from nexus.storage.repositories import add_event, get_assets

logger = logging.getLogger(__name__)

STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "this",
    "that",
    "into",
    "after",
    "before",
    "about",
    "amid",
    "over",
    "under",
    "will",
    "says",
    "said",
    "new",
    "crypto",
    "cryptocurrency",
    "market",
    "markets",
    "price",
    "prices",
    "today",
    "now",
}

CATEGORY_HORIZONS = {
    "exploit": "1d",
    "listing": "1d",
    "token_unlock": "1d",
    "macro": "1d",
    "etf": "1w",
    "regulation": "1w",
    "partnership": "1w",
    "upgrade": "1w",
    "funding": "1w",
    "general": "1d",
}

TRACKING_PARAMS = {
    "gclid",
    "fbclid",
    "ref",
    "source",
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
}


@dataclass
class NewsDraft:
    event_id: str
    source: str
    source_tier: str
    url: str
    canonical_url: str
    title: str
    summary: str
    published_at: datetime
    collected_at: datetime
    text_hash: str
    category: str
    credibility: float
    direction: str
    impact_horizon: str
    confidence: float
    is_high_impact: bool
    assets: list[str] = field(default_factory=list)
    cluster_id: str | None = None
    analysis_status: str = "rules"
    analysis_json: str | None = None
    model: str | None = None
    prompt_version: str | None = None

    def as_event(self) -> NewsEvent:
        return NewsEvent(
            event_id=self.event_id,
            source=self.source,
            source_tier=self.source_tier,
            url=self.url,
            canonical_url=self.canonical_url,
            title=self.title,
            summary=self.summary,
            published_at=self.published_at,
            collected_at=self.collected_at,
            text_hash=self.text_hash,
            cluster_id=self.cluster_id,
            category=self.category,
            credibility=self.credibility,
            direction=self.direction,
            impact_horizon=self.impact_horizon,
            confidence=self.confidence,
            is_high_impact=self.is_high_impact,
            analysis_status=self.analysis_status,
            analysis_json=self.analysis_json,
            model=self.model,
            prompt_version=self.prompt_version,
        )


def normalize_title(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def canonicalize_url(value: str) -> str:
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return value.strip()
    query = [
        (key, item)
        for key, item in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in TRACKING_PARAMS
    ]
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            parts.path.rstrip("/") or "/",
            urlencode(query),
            "",
        )
    )


def make_event_id(source: str, title: str, published_at: datetime, url: str = "") -> str:
    stamp = published_at.astimezone(UTC).replace(second=0, microsecond=0).isoformat()
    payload = f"{source.strip().lower()}|{normalize_title(title)}|{stamp}|{canonicalize_url(url)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def make_text_hash(title: str, summary: str) -> str:
    return hashlib.sha256(
        f"{normalize_title(title)}|{normalize_title(summary)}".encode()
    ).hexdigest()


def _keyword_pattern(keywords: Iterable[str]) -> re.Pattern[str] | None:
    cleaned = [re.escape(word.strip()) for word in keywords if word.strip()]
    if not cleaned:
        return None
    return re.compile(r"\b(?:" + "|".join(cleaned) + r")\b", re.IGNORECASE)


def classify_category(title: str, summary: str, config: NewsConfig) -> str:
    text = f"{title} {summary}"
    for category, keywords in config.category_keywords.items():
        pattern = _keyword_pattern(keywords)
        if pattern and pattern.search(text):
            return category
    return "general"


def map_assets(
    title: str,
    summary: str,
    active_assets: Sequence[Asset],
    config: NewsConfig,
) -> list[str]:
    text = f"{title} {summary}"
    matched: list[str] = []
    for asset in active_assets:
        aliases = set(config.asset_aliases.get(asset.base.upper(), []))
        aliases.add(asset.base)
        pattern = _keyword_pattern(aliases)
        if pattern and pattern.search(text):
            matched.append(asset.base.upper())
    if matched:
        return sorted(set(matched))
    return ["GENERAL"]


def credibility_for_tier(tier: str, config: NewsConfig) -> float:
    return float(
        config.credibility_tiers.get(tier.lower(), config.credibility_tiers.get("unknown", 0.35))
    )


def _vader_score(text: str) -> tuple[float, float]:
    try:
        analyzer = _vader_analyzer()
    except ImportError:  # pragma: no cover - dependency is declared
        return 0.0, 0.0
    compound = float(analyzer.polarity_scores(text)["compound"])
    return compound, min(1.0, abs(compound))


_VADER = None


def _vader_analyzer():  # noqa: ANN202
    global _VADER
    if _VADER is None:
        from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

        _VADER = SentimentIntensityAnalyzer()
    return _VADER


def score_direction(title: str, summary: str, category: str) -> tuple[str, float, str]:
    compound, confidence = _vader_score(f"{title}. {summary}")
    if category == "exploit":
        return "bearish", max(0.7, confidence), "1d"
    if category in {"listing", "partnership", "upgrade", "funding"} and compound > -0.25:
        return "bullish", max(0.45, confidence), CATEGORY_HORIZONS.get(category, "1w")
    if category == "regulation" and any(
        word in f"{title} {summary}".lower()
        for word in ("ban", "lawsuit", "charges", "crackdown", "delist")
    ):
        return "bearish", max(0.55, confidence), "1w"
    if compound >= 0.15:
        return "bullish", confidence, CATEGORY_HORIZONS.get(category, "1d")
    if compound <= -0.15:
        return "bearish", confidence, CATEGORY_HORIZONS.get(category, "1d")
    return "neutral", confidence, CATEGORY_HORIZONS.get(category, "1d")


def build_draft(entry: NewsEntry, active_assets: Sequence[Asset], config: NewsConfig) -> NewsDraft:
    category = classify_category(entry.title, entry.summary, config)
    assets = map_assets(entry.title, entry.summary, active_assets, config)
    credibility = credibility_for_tier(entry.source_tier, config)
    direction, confidence, horizon = score_direction(entry.title, entry.summary, category)
    high_impact = category in config.high_impact_categories or (
        entry.source_tier.lower() == "official" and credibility >= 0.9
    )
    return NewsDraft(
        event_id=make_event_id(entry.source, entry.title, entry.published_at, entry.url),
        source=entry.source,
        source_tier=entry.source_tier,
        url=entry.url,
        canonical_url=canonicalize_url(entry.url),
        title=entry.title[:500],
        summary=entry.summary[:1000],
        published_at=entry.published_at.astimezone(UTC),
        collected_at=entry.collected_at.astimezone(UTC),
        text_hash=make_text_hash(entry.title, entry.summary),
        category=category,
        credibility=credibility,
        direction=direction,
        impact_horizon=horizon,
        confidence=confidence,
        is_high_impact=high_impact,
        assets=assets,
    )


def is_crypto_relevant(
    title: str,
    summary: str,
    assets: Sequence[str],
    config: NewsConfig,
) -> bool:
    if any(asset != "GENERAL" for asset in assets):
        return True
    text = f"{title} {summary}"
    pattern = _keyword_pattern(config.relevance_keywords)
    return bool(pattern and pattern.search(text))


def title_tokens(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", normalize_title(title))
    return {word for word in words if len(word) > 2 and word not in STOPWORDS}


def title_similarity(left: str, right: str) -> float:
    left_tokens = title_tokens(left)
    right_tokens = title_tokens(right)
    if not left_tokens or not right_tokens:
        return SequenceMatcher(None, normalize_title(left), normalize_title(right)).ratio()
    intersection = len(left_tokens & right_tokens)
    union = len(left_tokens | right_tokens)
    jaccard = intersection / union if union else 0.0
    sequence = SequenceMatcher(None, normalize_title(left), normalize_title(right)).ratio()
    return max(jaccard, sequence)


def assign_cluster(
    session: Session,
    draft: NewsDraft,
    config: NewsConfig,
) -> str:
    """Attach a new event to a near-duplicate cluster or create one."""
    since = draft.published_at - timedelta(hours=config.cluster_window_hours)
    recent = session.scalars(
        select(NewsEvent)
        .where(NewsEvent.published_at >= since)
        .order_by(NewsEvent.published_at.desc())
        .limit(500)
    ).all()
    best_event: NewsEvent | None = None
    best_score = 0.0
    for event in recent:
        score = title_similarity(draft.title, event.title)
        if score > best_score:
            best_event, best_score = event, score

    if best_event is not None and best_score >= config.min_title_similarity:
        cluster_id = best_event.cluster_id or best_event.event_id
        cluster = session.get(NewsCluster, cluster_id)
        if cluster is None:
            cluster = NewsCluster(
                cluster_id=cluster_id,
                representative_event_id=best_event.event_id,
                member_count=1,
                first_seen=best_event.published_at,
                last_seen=best_event.published_at,
            )
            session.add(cluster)
        cluster.member_count += 1
        last_seen = cluster.last_seen
        if getattr(last_seen, "tzinfo", None) is None:
            last_seen = last_seen.replace(tzinfo=UTC)
        cluster.last_seen = max(last_seen, draft.published_at)
        return cluster_id

    cluster_id = draft.event_id
    session.add(
        NewsCluster(
            cluster_id=cluster_id,
            representative_event_id=draft.event_id,
            member_count=1,
            first_seen=draft.published_at,
            last_seen=draft.published_at,
        )
    )
    return cluster_id


def store_draft(session: Session, draft: NewsDraft, config: NewsConfig) -> bool:
    """Insert one event. Returns False when it already exists."""
    if session.get(NewsEvent, draft.event_id) is not None:
        return False
    draft.cluster_id = assign_cluster(session, draft, config)
    session.add(draft.as_event())
    session.flush()
    for asset in draft.assets:
        session.add(
            NewsEventAsset(
                event_id=draft.event_id,
                asset=asset.upper(),
                relevance=1.0,
            )
        )
    return True


def _record_feed_health(session: Session, report: NewsFetchReport) -> None:
    for feed in report.feeds:
        if feed.ok:
            add_event(
                session,
                component="news",
                event_type="feed_ok",
                message=f"{feed.source}: {len(feed.items)} entries",
            )
        else:
            add_event(
                session,
                component="news",
                severity="warning",
                event_type="feed_error",
                message=f"{feed.source}: {feed.error}",
            )


def run_news_cycle(
    settings: Settings,
    database: Database,
    *,
    client: RSSNewsClient | None = None,
    ai_analyzer: Any | None = None,
    max_items: int | None = None,
) -> dict[str, int]:
    """Fetch feeds, classify/dedupe, optionally enrich, and persist."""
    owns_client = client is None
    if client is None:
        client = RSSNewsClient(
            [feed.model_dump() for feed in settings.news.feeds],
            timeout=settings.news.request_timeout_seconds,
            max_items_per_feed=settings.news.max_items_per_feed,
            exclude_title_patterns=settings.news.exclude_title_patterns,
            raw_dir=settings.raw_dir,
        )
    report = client.fetch_all()
    entries = report.entries[:max_items] if max_items else report.entries

    with database.session() as session:
        active_assets = get_assets(session)
    drafts = [build_draft(entry, active_assets, settings.news) for entry in entries]
    filtered = sum(
        1
        for draft in drafts
        if not is_crypto_relevant(draft.title, draft.summary, draft.assets, settings.news)
    )
    drafts = [
        draft
        for draft in drafts
        if is_crypto_relevant(draft.title, draft.summary, draft.assets, settings.news)
    ]
    high_impact = sum(1 for draft in drafts if draft.is_high_impact)

    event_ids = [draft.event_id for draft in drafts]
    existing_ids: set[str] = set()
    if event_ids:
        with database.session() as session:
            existing_ids = set(
                session.scalars(
                    select(NewsEvent.event_id).where(NewsEvent.event_id.in_(event_ids))
                ).all()
            )

    new_drafts = []
    seen: set[str] = set()
    duplicates = 0
    for draft in drafts:
        if draft.event_id in existing_ids or draft.event_id in seen:
            duplicates += 1
            continue
        seen.add(draft.event_id)
        new_drafts.append(draft)

    ai_calls = 0
    if ai_analyzer is not None:
        for draft in new_drafts:
            if not draft.is_high_impact:
                continue
            analysis = ai_analyzer.analyze(draft)
            if analysis is None:
                continue
            ai_calls += 1
            draft.analysis_status = "ai"
            draft.analysis_json = json.dumps(analysis, default=str)
            draft.model = getattr(ai_analyzer, "model_identifier", None)
            draft.prompt_version = "news-v1"
            ai_direction = str(analysis.get("direction", "")).lower()
            if ai_direction in {"bullish", "bearish", "neutral"}:
                draft.direction = ai_direction
            draft.confidence = float(
                analysis.get("confidence", draft.confidence) or draft.confidence
            )
            ai_assets = analysis.get("affected_assets") or []
            if isinstance(ai_assets, list):
                known = {asset.base.upper() for asset in active_assets}
                merged = {asset.upper() for asset in draft.assets if asset != "GENERAL"}
                merged.update(
                    str(asset).upper() for asset in ai_assets if str(asset).upper() in known
                )
                draft.assets = sorted(merged) if merged else draft.assets

    inserted = 0
    with database.session() as session:
        for draft in new_drafts:
            if store_draft(session, draft, settings.news):
                inserted += 1
        _record_feed_health(session, report)
        add_event(
            session,
            component="news",
            event_type="cycle",
            message=(
                f"News cycle: fetched={len(entries)} inserted={inserted} "
                f"duplicates={duplicates} filtered={filtered} "
                f"high_impact={high_impact} ai_calls={ai_calls}"
            ),
        )
    if owns_client:
        client.close()
    logger.info(
        "News cycle complete: fetched=%d inserted=%d duplicates=%d "
        "filtered=%d high_impact=%d ai_calls=%d",
        len(entries),
        inserted,
        duplicates,
        filtered,
        high_impact,
        ai_calls,
    )
    return {
        "fetched": len(entries),
        "inserted": inserted,
        "duplicates": duplicates,
        "filtered": filtered,
        "high_impact": high_impact,
        "ai_calls": ai_calls,
        "feeds_ok": report.feeds_ok,
        "feeds_failed": report.feeds_failed,
    }
