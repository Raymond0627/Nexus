"""Settings, safety, and secrets tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from nexus.core.safety import SafetyError, assert_paper_mode
from nexus.core.settings import (
    AppConfig,
    Secrets,
    Settings,
    TradingConfig,
    clear_settings_cache,
    get_settings,
)


def test_yaml_settings_load() -> None:
    settings = Settings()
    assert settings.app.name == "NEXUS Crypto AI"
    assert settings.trading.mode == "paper"
    assert settings.trading.live_trading_enabled is False
    assert settings.analysis.base_timeframe in settings.analysis.timeframes
    assert settings.universe.target_count == 50


def test_live_and_leverage_are_rejected() -> None:
    with pytest.raises(ValidationError):
        TradingConfig(live_trading_enabled=True)
    with pytest.raises(ValidationError):
        TradingConfig(leverage_enabled=True)
    with pytest.raises(ValidationError):
        TradingConfig(mode="live")


def test_non_loopback_api_is_rejected() -> None:
    with pytest.raises(ValidationError):
        AppConfig(api_host="0.0.0.0")


def test_assert_paper_mode() -> None:
    settings = Settings()
    assert_paper_mode(settings)

    class FakeTrading:
        mode = "paper"
        live_trading_enabled = True
        leverage_enabled = False

    class FakeApp:
        api_host = "127.0.0.1"

    class FakeSettings:
        trading = FakeTrading()
        app = FakeApp()

    with pytest.raises(SafetyError):
        assert_paper_mode(FakeSettings())  # type: ignore[arg-type]


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_TRADING__MAX_OPEN_POSITIONS", "7")
    clear_settings_cache()
    try:
        settings = get_settings()
        assert settings.trading.max_open_positions == 7
    finally:
        clear_settings_cache()


def test_secrets_are_not_plain_strings() -> None:
    secrets = Secrets(_env_file=None, deepseek_api_key="secret-value")
    assert secrets.has_deepseek
    assert "secret-value" not in str(secrets.deepseek_api_key)
    assert secrets.deepseek_api_key.get_secret_value() == "secret-value"
