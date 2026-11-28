"""OpenAI-compatible chat-completions client shared by AI providers."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import httpx

from nexus import __version__

logger = logging.getLogger(__name__)

USER_AGENT = f"nexus-crypto-ai/{__version__}"


class AIProviderError(RuntimeError):
    """Raised when an LLM provider fails or returns invalid structured output."""


class OpenAICompatibleClient:
    """Minimal client for providers exposing ``POST /chat/completions``.

    The LLM is used for interpretation and research synthesis only. This class
    has no access to order execution, exchange keys, or account balances.
    """

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str,
        model: str,
        variant: str | None = None,
        timeout: float = 90.0,
        client: httpx.Client | None = None,
        provider_name: str = "openai-compatible",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("An API key is required")
        if not base_url:
            raise ValueError("A base URL is required")
        self.provider_name = provider_name
        self.model = model
        self.variant = variant or ""
        self.last_usage: dict[str, Any] = {}
        self.last_latency_ms = 0
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        }
        if extra_headers:
            headers.update(extra_headers)
        self._client = client or httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            headers=headers,
        )

    @property
    def model_identifier(self) -> str:
        """The provider model ID; variants are request options, not ID suffixes."""
        return self.model

    def _payload(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        temperature: float,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model_identifier,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if self.variant:
            payload["reasoning_effort"] = self.variant
        return payload

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> OpenAICompatibleClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def chat_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        required_keys: set[str] | None = None,
        max_tokens: int = 1200,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        """Request a JSON object and reject malformed/unsupported output."""
        payload = self._payload(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        started = time.monotonic()
        try:
            response = self._client.post("/chat/completions", json=payload)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            body = exc.response.text[:500].replace("\n", " ")
            raise AIProviderError(
                f"{self.provider_name} request failed: HTTP {exc.response.status_code}: {body}"
            ) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise AIProviderError(f"{self.provider_name} request failed: {exc}") from exc
        finally:
            self.last_latency_ms = int((time.monotonic() - started) * 1000)

        self.last_usage = data.get("usage", {}) if isinstance(data, dict) else {}
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
            finish_reason = choice.get("finish_reason")
        except (KeyError, IndexError, TypeError) as exc:
            raise AIProviderError(
                f"{self.provider_name} returned an invalid chat response"
            ) from exc
        if not content:
            raise AIProviderError(
                f"{self.provider_name} returned empty content "
                f"(finish_reason={finish_reason}); reasoning may have consumed max_tokens"
            )
        cleaned = content.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:]
            cleaned = cleaned.strip()
        try:
            parsed = json.loads(cleaned)
        except (TypeError, json.JSONDecodeError) as exc:
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start >= 0 and end > start:
                try:
                    parsed = json.loads(cleaned[start : end + 1])
                except json.JSONDecodeError:
                    parsed = None
            else:
                parsed = None
            if parsed is None:
                raise AIProviderError(
                    f"{self.provider_name} returned invalid JSON "
                    f"(finish_reason={finish_reason}, chars={len(cleaned)})"
                ) from exc
        if not isinstance(parsed, dict):
            raise AIProviderError(f"{self.provider_name} response must be a JSON object")
        if required_keys:
            missing = required_keys - set(parsed)
            if missing:
                raise AIProviderError(
                    f"{self.provider_name} response missing keys: {sorted(missing)}"
                )
        return parsed
