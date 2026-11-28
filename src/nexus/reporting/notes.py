"""Obsidian note rendering and write path for news events."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import UTC
from pathlib import Path
from typing import Any

from nexus.ai.memory.obsidian import ObsidianClient
from nexus.storage.models import NewsEvent


def slugify(value: str, max_length: int = 80) -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "-", value.lower()).strip("-")
    return text[:max_length].strip("-") or "event"


def _analysis(event: NewsEvent) -> dict[str, Any]:
    if not event.analysis_json:
        return {}
    try:
        payload = json.loads(event.analysis_json)
    except (TypeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def render_event_note(event: NewsEvent, assets: Iterable[str]) -> str:
    analysis = _analysis(event)
    asset_list = sorted({str(asset).upper() for asset in assets if asset})
    facts = analysis.get("key_facts") if isinstance(analysis.get("key_facts"), list) else []
    uncertainties = (
        analysis.get("uncertainties") if isinstance(analysis.get("uncertainties"), list) else []
    )
    interpretation = str(analysis.get("interpretation", "") or "")
    status = "ai" if event.analysis_status == "ai" else "rules"
    frontmatter = [
        "---",
        "type: market-event",
        f"event_id: {event.event_id}",
        f"asset: [{', '.join(asset_list)}]",
        f"event_category: {event.category}",
        f"published_at: {event.published_at.isoformat() if event.published_at else ''}",
        f"collected_at: {event.collected_at.isoformat() if event.collected_at else ''}",
        f"source_name: {event.source}",
        f"source_url: {event.url}",
        f"credibility: {event.credibility:.2f}",
        f"direction: {event.direction}",
        f"impact_horizon: {event.impact_horizon}",
        f"analysis_model: {event.model or 'rules'}",
        f"prompt_version: {event.prompt_version or 'rules'}",
        f"status: {status}",
        "---",
    ]
    lines = [
        *frontmatter,
        f"# {event.title}",
        "",
        "## Verified facts",
        "",
    ]
    if facts:
        lines.extend(f"- {fact}" for fact in facts)
    else:
        lines.append("- No structured facts recorded yet.")
    lines.extend(
        [
            "",
            "## Interpretation (not a fact)",
            "",
            interpretation or "No AI interpretation was generated.",
            "",
            "## Potential affected assets",
            "",
            ", ".join(asset_list) if asset_list else "Market-wide",
            "",
            "## Uncertainties",
            "",
        ]
    )
    if uncertainties:
        lines.extend(f"- {item}" for item in uncertainties)
    else:
        lines.append("- None recorded.")
    lines.extend(
        [
            "",
            "## Source",
            "",
            f"- [{event.source}]({event.url})",
            f"- Published: {event.published_at.isoformat() if event.published_at else ''}",
            "",
            "## Follow-up and outcome",
            "",
            "- Pending. Add the verified outcome after the event horizon.",
            "",
        ]
    )
    return "\n".join(lines)


def event_note_path(event: NewsEvent) -> Path:
    stamp = event.published_at.astimezone(UTC).strftime("%Y-%m-%d")
    return Path("02-News-Events") / stamp / f"{stamp}-{slugify(event.title)}.md"


def write_event_note(
    client: ObsidianClient,
    event: NewsEvent,
    assets: Iterable[str],
) -> str:
    path = event_note_path(event)
    client.write_note(str(path), render_event_note(event, assets))
    return str(path)
