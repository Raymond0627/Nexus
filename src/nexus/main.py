"""ASGI entry point: ``uvicorn nexus.main:app``."""

from __future__ import annotations

from nexus.api.app import create_app

app = create_app()
