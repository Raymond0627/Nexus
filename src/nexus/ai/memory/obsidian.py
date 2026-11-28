"""OBSIDIAN research memory connector (Phase 9 scaffold).

The Local REST API plugin is desktop-oriented and normally uses a self-signed
HTTPS certificate. TLS verification defaults to true; set
``obsidian.verify_tls: false`` only if you understand the local trust boundary.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class ObsidianError(RuntimeError):
    """Raised when the local vault API fails."""


class ObsidianClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://127.0.0.1:27124",
        verify_tls: bool = True,
        timeout: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("Obsidian API key is required")
        self._client = client or httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            verify=verify_tls,
            headers={"Authorization": f"Bearer {api_key}"},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ObsidianClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def health(self) -> bool:
        try:
            response = self._client.get("/vault/")
            response.raise_for_status()
            return True
        except httpx.HTTPError as exc:
            logger.warning("Obsidian health check failed: %s", exc)
            return False

    def list_notes(self, directory: str = "") -> list[str]:
        path = f"/vault/{directory.strip('/')}/" if directory else "/vault/"
        try:
            response = self._client.get(path)
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ObsidianError(f"Could not list Obsidian notes: {exc}") from exc
        files = payload.get("files", payload if isinstance(payload, list) else [])
        return [str(item) for item in files]

    def read_note(self, path: str) -> str:
        try:
            response = self._client.get(f"/vault/{path.lstrip('/')}")
            response.raise_for_status()
            return response.text
        except httpx.HTTPError as exc:
            raise ObsidianError(f"Could not read note {path}: {exc}") from exc

    def write_note(self, path: str, content: str) -> None:
        try:
            response = self._client.put(
                f"/vault/{path.lstrip('/')}",
                headers={"Content-Type": "text/markdown"},
                content=content.encode("utf-8"),
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ObsidianError(f"Could not write note {path}: {exc}") from exc

    def search(self, query: str) -> list[dict[str, Any]]:
        try:
            response = self._client.post("/search/simple/", params={"query": query})
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ObsidianError(f"Obsidian search failed: {exc}") from exc
        return payload if isinstance(payload, list) else payload.get("results", [])
