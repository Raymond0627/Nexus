"""OpenCode Go provider (OpenAI-compatible gateway)."""

from __future__ import annotations

import uuid

from .openai_compatible import AIProviderError, OpenAICompatibleClient


class OpenCodeGoClient(OpenAICompatibleClient):
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str,
        model: str = "deepseek-v4.1-flash",
        variant: str | None = "max",
        timeout: float = 90.0,
        client=None,
        session_id: str | None = None,
    ) -> None:
        self.session_id = session_id or f"nexus-{uuid.uuid4().hex}"
        super().__init__(
            api_key,
            base_url=base_url,
            model=model,
            variant=variant,
            timeout=timeout,
            client=client,
            provider_name="OpenCode Go",
            extra_headers={"x-opencode-session": self.session_id},
        )


__all__ = ["AIProviderError", "OpenCodeGoClient"]
