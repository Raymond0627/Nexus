"""DeepSeek and Obsidian client contract tests (no live calls)."""

from __future__ import annotations

import httpx
import pytest
import respx

from nexus.ai.memory.obsidian import ObsidianClient, ObsidianError
from nexus.ai.providers.deepseek import AIProviderError, DeepSeekClient
from nexus.ai.providers.opencode_go import OpenCodeGoClient


@respx.mock
def test_opencode_go_model_variant() -> None:
    route = respx.post("https://opencode.example/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": '{"direction": "bearish", "confidence": 0.7}'}}
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )
    )
    with OpenCodeGoClient(
        "test-key",
        base_url="https://opencode.example/v1",
        model="deepseek-v4.1-flash",
        variant="max",
    ) as client:
        assert client.model_identifier == "deepseek-v4.1-flash#max"
        result = client.chat_json(system_prompt="x", user_prompt="y")
    assert result["direction"] == "bearish"
    assert route.called
    assert client.last_usage["prompt_tokens"] == 10


@respx.mock
def test_deepseek_chat_json() -> None:
    route = respx.post("https://api.deepseek.com/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"direction": "bullish", "confidence": 0.6}'}}]
            },
        )
    )
    with DeepSeekClient("test-key") as client:
        result = client.chat_json(
            system_prompt="Return JSON",
            user_prompt="Analyse BTC",
            required_keys={"direction", "confidence"},
        )
    assert result["direction"] == "bullish"
    assert route.called


@respx.mock
def test_deepseek_rejects_malformed_json() -> None:
    respx.post("https://api.deepseek.com/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "not json"}}]},
        )
    )
    with DeepSeekClient("test-key") as client:
        with pytest.raises(AIProviderError):
            client.chat_json(system_prompt="x", user_prompt="y")


@respx.mock
def test_obsidian_health_and_write() -> None:
    respx.get("https://127.0.0.1:27124/vault/").mock(
        return_value=httpx.Response(200, json={"files": ["a.md"]})
    )
    put = respx.put("https://127.0.0.1:27124/vault/note.md").mock(return_value=httpx.Response(204))
    with ObsidianClient("test-key", verify_tls=False) as client:
        assert client.health() is True
        client.write_note("note.md", "# Note")
    assert put.called


@respx.mock
def test_obsidian_errors_are_wrapped() -> None:
    respx.get("https://127.0.0.1:27124/vault/").mock(return_value=httpx.Response(500, text="boom"))
    respx.get("https://127.0.0.1:27124/vault/missing.md").mock(
        return_value=httpx.Response(404, text="missing")
    )
    with ObsidianClient("test-key", verify_tls=False) as client:
        assert client.health() is False
        with pytest.raises(ObsidianError):
            client.read_note("missing.md")
