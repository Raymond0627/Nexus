"""Phase 15 paper-observation gate tracking."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select

from nexus.core.settings import Settings
from nexus.storage.db import Database
from nexus.storage.models import PortfolioSnapshot

OBSERVATION_DAYS = 7


def observation_status(settings: Settings, database: Database) -> dict[str, Any]:
    path = settings.resolve_path("data/observation_start.json")
    if not path.exists():
        return {
            "started": False,
            "started_at": None,
            "required_days": OBSERVATION_DAYS,
            "elapsed_days": 0.0,
            "remaining_days": float(OBSERVATION_DAYS),
            "complete": False,
            "snapshots": 0,
            "latest_snapshot": None,
            "note": "Start the observation marker after the paper release is stable.",
        }
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        started_at = datetime.fromisoformat(str(payload["started_at"]))
    except (KeyError, TypeError, ValueError, OSError) as exc:
        return {
            "started": False,
            "started_at": None,
            "required_days": OBSERVATION_DAYS,
            "elapsed_days": 0.0,
            "remaining_days": float(OBSERVATION_DAYS),
            "complete": False,
            "snapshots": 0,
            "latest_snapshot": None,
            "note": f"Observation marker is unreadable: {exc}",
        }
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=UTC)

    with database.session() as session:
        snapshots = int(session.scalar(select(func.count()).select_from(PortfolioSnapshot)) or 0)
        latest = session.scalar(select(func.max(PortfolioSnapshot.created_at)))

    now = datetime.now(UTC)
    elapsed = max(0.0, (now - started_at).total_seconds() / 86_400.0)
    if isinstance(latest, str):
        try:
            latest = datetime.fromisoformat(latest)
        except ValueError:
            latest = None
    if latest is not None and latest.tzinfo is None:
        latest = latest.replace(tzinfo=UTC)
    latest_iso = latest.isoformat() if hasattr(latest, "isoformat") else None
    return {
        "started": True,
        "started_at": started_at.isoformat(),
        "required_days": OBSERVATION_DAYS,
        "elapsed_days": round(elapsed, 2),
        "remaining_days": round(max(0.0, OBSERVATION_DAYS - elapsed), 2),
        "complete": elapsed >= OBSERVATION_DAYS,
        "snapshots": snapshots,
        "latest_snapshot": latest_iso,
        "note": (
            "Elapsed time is necessary but not sufficient. Review scheduler uptime, "
            "equity snapshots, logs, and incidents before accepting the gate."
        ),
    }
