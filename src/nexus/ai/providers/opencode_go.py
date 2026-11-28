"""OpenCode Go provider (OpenAI-compatible gateway)."""

from __future__ import annotations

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
    ) -> None:
        super().__init__(
            api_key,
            base_url=base_url,
            model=model,
            variant=variant,
            timeout=timeout,
            client=client,
            provider_name="OpenCode Go",
        )


__all__ = ["AIProviderError", "OpenCodeGoClient"]
