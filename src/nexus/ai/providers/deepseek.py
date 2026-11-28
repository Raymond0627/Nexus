"""DeepSeek direct API client (fallback provider)."""

from __future__ import annotations

from .openai_compatible import AIProviderError, OpenAICompatibleClient


class DeepSeekClient(OpenAICompatibleClient):
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.deepseek.com",
        model: str = "deepseek-chat",
        variant: str | None = None,
        timeout: float = 60.0,
        client=None,
    ) -> None:
        super().__init__(
            api_key,
            base_url=base_url,
            model=model,
            variant=variant,
            timeout=timeout,
            client=client,
            provider_name="DeepSeek",
        )


__all__ = ["AIProviderError", "DeepSeekClient"]
