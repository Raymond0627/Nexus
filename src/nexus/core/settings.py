"""Typed configuration loaded from YAML and environment variables.

Precedence (highest first):
1. Explicit constructor arguments (tests).
2. ``NEXUS_*`` environment variables (nested with ``__``).
3. ``.env`` values.
4. ``config/settings.yaml``.
5. Field defaults.

Secrets are kept in a separate :class:`Secrets` object and are never serialised
into API responses or logs.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CONFIG_FILE = PROJECT_ROOT / "config" / "settings.yaml"
ENV_FILE = PROJECT_ROOT / ".env"


class AppConfig(BaseModel):
    name: str = "NEXUS Crypto AI"
    environment: Literal["development", "test", "production"] = "development"
    timezone_storage: Literal["UTC"] = "UTC"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1024, le=65535)
    dashboard_origin: str = "http://127.0.0.1:5173"

    @field_validator("api_host")
    @classmethod
    def _loopback_only(cls, value: str) -> str:
        if value not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("NEXUS API must bind to a loopback address")
        return value


class TradingConfig(BaseModel):
    mode: Literal["paper"] = "paper"
    live_trading_enabled: bool = False
    manual_approval_required: bool = True
    starting_balance: float = Field(default=10_000.0, gt=0)
    quote_currency: str = "USDT"
    leverage_enabled: bool = False
    max_open_positions: int = Field(default=3, ge=1, le=20)
    risk_per_trade_pct: float = Field(default=0.5, gt=0, le=10)
    max_stake_pct: float = Field(default=25.0, gt=0, le=100)
    daily_loss_limit_pct: float = Field(default=2.0, gt=0, le=50)
    max_total_exposure_pct: float = Field(default=75.0, gt=0, le=100)
    max_correlation: float = Field(default=0.85, gt=0, le=1)
    min_signal_strength: float = Field(default=0.15, ge=0, le=1)
    fee_pct: float = Field(default=0.1, ge=0, le=5)
    slippage_bps: float = Field(default=5.0, ge=0, le=100)
    kill_switch_file: str = "data/STOP_TRADING"

    @model_validator(mode="after")
    def _paper_only(self) -> TradingConfig:
        if self.mode != "paper" or self.live_trading_enabled:
            raise ValueError("NEXUS is paper-trading only; live trading is disabled")
        if self.leverage_enabled:
            raise ValueError("Spot leverage is disabled; use the paper futures account")
        return self


class BotsConfig(BaseModel):
    enabled: bool = True
    starting_balance: float = Field(default=10_000.0, gt=0)
    default_leverage: float = Field(default=3.0, ge=1, le=30)
    max_leverage: float = Field(default=30.0, ge=1, le=30)
    risk_per_trade_pct: float = Field(default=0.25, gt=0, le=5)
    daily_loss_limit_pct: float = Field(default=2.0, gt=0, le=20)
    max_total_margin_pct: float = Field(default=50.0, gt=0, le=100)
    max_notional_pct: float = Field(default=500.0, gt=0, le=2000)
    cooldown_minutes: int = Field(default=5, ge=0, le=120)
    time_stop_minutes: int = Field(default=30, ge=1, le=240)
    max_new_per_cycle: int = Field(default=3, ge=1, le=20)
    entry_threshold: float = Field(default=0.15, ge=0, le=1)
    max_spread_bps: float = Field(default=10.0, gt=0, le=100)
    execution_mode: Literal["taker", "maker_post_only", "maker_then_taker"] = "maker_then_taker"
    maker_tp: bool = True

    @model_validator(mode="after")
    def _caps(self) -> BotsConfig:
        if self.default_leverage > self.max_leverage:
            raise ValueError("bots.default_leverage must not exceed max_leverage")
        return self


class FuturesConfig(BaseModel):
    """Paper-only perpetual futures simulator settings."""

    enabled: bool = True
    starting_balance: float = Field(default=10_000.0, gt=0)
    symbols: list[str] = Field(default_factory=list)
    timeframe: str = "1m"
    max_leverage: float = Field(default=30.0, ge=1, le=30)
    default_leverage: float = Field(default=3.0, ge=1, le=30)
    taker_fee_pct: float = Field(default=0.05, ge=0, le=1)
    maker_fee_pct: float = Field(default=0.02, ge=0, le=1)
    slippage_bps: float = Field(default=2.0, ge=0, le=50)
    maintenance_margin_pct: float = Field(default=0.5, gt=0, le=10)
    max_positions: int = Field(default=2, ge=1, le=10)
    risk_per_trade_pct: float = Field(default=0.5, gt=0, le=5)
    max_margin_pct: float = Field(default=25.0, gt=0, le=100)
    max_total_margin_pct: float = Field(default=50.0, gt=0, le=100)
    max_notional_pct: float = Field(default=500.0, gt=0, le=2000)
    daily_loss_limit_pct: float = Field(default=2.0, gt=0, le=20)
    min_signal_strength: float = Field(default=0.15, ge=0, le=1)
    max_spread_bps: float = Field(default=10.0, gt=0, le=100)
    mark_refresh_seconds: int = Field(default=1, ge=1, le=60)
    mark_base_url: str = "https://fapi.binance.com"
    kill_switch_file: str = "data/STOP_TRADING"

    @model_validator(mode="after")
    def _paper_futures_only(self) -> FuturesConfig:
        if self.default_leverage > self.max_leverage:
            raise ValueError("futures.default_leverage must not exceed max_leverage")
        if self.max_leverage > 30:
            raise ValueError("Paper futures leverage is capped at 30x")
        return self


class EvGateConfig(BaseModel):
    """Fee-aware expected-value gate for bot entries."""

    enabled: bool = True
    min_edge_multiple: float = Field(default=1.0, ge=0, le=10)
    min_tp_cost_multiple: float = Field(default=3.0, ge=0, le=20)
    require_probability_edge_timeframes: list[str] = Field(default_factory=lambda: ["1s"])
    funding_period_hours: float = Field(default=8.0, gt=0, le=24)
    max_stop_fraction_of_liquidation: float = Field(default=0.3, gt=0, le=1)


class StreamingConfig(BaseModel):
    """Binance USD-M websocket ingest and market recorder."""

    enabled: bool = True
    base_url: str = "wss://fstream.binance.com/stream"
    spot_base_url: str = "wss://stream.binance.com:9443/stream"
    spot_enabled: bool = True
    spot_streams: list[str] = Field(default_factory=lambda: ["aggTrade"])
    symbols: list[str] = Field(
        default_factory=lambda: ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"]
    )
    streams: list[str] = Field(
        default_factory=lambda: ["markPrice@1s", "bookTicker", "aggTrade", "depth5@100ms"]
    )
    stale_after_seconds: float = Field(default=5.0, gt=0, le=120)
    snapshot_seconds: float = Field(default=1.0, ge=0.5, le=10)
    latency_window: int = Field(default=2000, ge=100, le=20000)
    recorder_enabled: bool = True
    recorder_dir: str = "data/parquet/streams"
    flush_seconds: int = Field(default=60, ge=5, le=600)
    retention_days: int = Field(default=14, ge=1, le=365)
    max_disk_gb: float = Field(default=5.0, gt=0, le=500)


class ProviderConfig(BaseModel):
    binance_base_url: str = "https://api.binance.com"
    coingecko_base_url: str = "https://api.coingecko.com/api/v3"
    request_timeout_seconds: float = Field(default=20.0, gt=0)
    max_retries: int = Field(default=3, ge=0, le=10)
    min_request_interval_seconds: float = Field(default=0.15, ge=0, le=5)


class UniverseConfig(BaseModel):
    target_count: int = Field(default=50, ge=1, le=100)
    quote_asset: str = "USDT"
    min_24h_quote_volume: float = Field(default=5_000_000, ge=0)
    max_spread_bps: float = Field(default=25.0, gt=0)
    exclude_leveraged_tokens: bool = True
    exclude_stablecoins_from_directional_signals: bool = True
    exclude_bases: list[str] = Field(default_factory=list)
    leveraged_suffixes: list[str] = Field(default_factory=list)


class AnalysisConfig(BaseModel):
    scheduler_enabled: bool = False
    scheduled_interval_minutes: int = Field(default=15, ge=1, le=1440)
    base_timeframe: str = "1h"
    timeframes: list[str] = Field(default_factory=lambda: ["1h", "4h", "1d"])
    history_days: int = Field(default=365, ge=7, le=2000)
    horizons: list[str] = Field(default_factory=lambda: ["1h", "4h", "1d"])
    feature_version: str = "technical-v1"

    @field_validator("timeframes")
    @classmethod
    def _timeframes_non_empty(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("analysis.timeframes must not be empty")
        return value

    @model_validator(mode="after")
    def _base_in_timeframes(self) -> AnalysisConfig:
        if self.base_timeframe not in self.timeframes:
            raise ValueError("analysis.base_timeframe must be one of analysis.timeframes")
        return self


class AIConfig(BaseModel):
    enabled: bool = False
    provider: Literal["opencode_go", "deepseek", "none"] = "opencode_go"
    opencode_go_base_url: str = ""
    model: str = "deepseek-v4.1-flash"
    # OpenCode Go variant/effort. Sent as reasoning_effort, never appended to the model ID.
    variant: str = "max"
    api_key_env: str = "OPENCODE_GO_API_KEY"
    secondary_provider_enabled: bool = False
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    daily_budget_usd: float = Field(default=2.0, ge=0)
    max_event_calls: int = Field(default=20, ge=0)
    high_impact_only: bool = True
    require_json_schema: bool = True


class NewsFeed(BaseModel):
    name: str
    url: str
    tier: str = "aggregator"
    enabled: bool = True


class NewsConfig(BaseModel):
    enabled: bool = True
    poll_interval_minutes: int = Field(default=15, ge=1, le=1440)
    max_items_per_feed: int = Field(default=50, ge=1, le=500)
    request_timeout_seconds: float = Field(default=20.0, gt=0)
    cluster_window_hours: int = Field(default=24, ge=1, le=168)
    min_title_similarity: float = Field(default=0.82, ge=0.5, le=1.0)
    exclude_title_patterns: list[str] = Field(default_factory=list)
    feeds: list[NewsFeed] = Field(default_factory=list)
    credibility_tiers: dict[str, float] = Field(
        default_factory=lambda: {
            "official": 0.95,
            "major": 0.80,
            "aggregator": 0.55,
            "unknown": 0.35,
        }
    )
    asset_aliases: dict[str, list[str]] = Field(default_factory=dict)
    category_keywords: dict[str, list[str]] = Field(default_factory=dict)
    high_impact_categories: list[str] = Field(default_factory=list)
    relevance_keywords: list[str] = Field(default_factory=list)


class MacroSeries(BaseModel):
    series_id: str
    symbol: str
    name: str
    unit: str = ""


class MacroConfig(BaseModel):
    enabled: bool = True
    poll_interval_minutes: int = Field(default=60, ge=15, le=1440)
    yahoo_base_url: str = "https://query1.finance.yahoo.com"
    series: list[MacroSeries] = Field(default_factory=list)


class ObsidianConfig(BaseModel):
    enabled: bool = True
    base_url: str = "https://127.0.0.1:27124"
    vault: str = "Crypto-Intelligence"
    # The Local REST API plugin uses a self-signed local certificate by default.
    # Keep this false only for loopback; switch to the HTTP endpoint if preferred.
    verify_tls: bool = False


class StorageConfig(BaseModel):
    database_path: str = "data/database/nexus.sqlite"
    parquet_dir: str = "data/parquet"
    raw_dir: str = "data/raw"
    retention_days: int = Field(default=400, ge=30, le=3650)


class LoggingConfig(BaseModel):
    level: str = "INFO"
    file: str = "logs/nexus.log"
    max_bytes: int = Field(default=5_242_880, ge=1024)
    backup_count: int = Field(default=3, ge=0, le=20)


class Settings(BaseSettings):
    """Application settings with YAML and environment layering."""

    model_config = SettingsConfigDict(
        env_prefix="NEXUS_",
        env_nested_delimiter="__",
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        yaml_file=str(CONFIG_FILE),
    )

    app: AppConfig = Field(default_factory=AppConfig)
    trading: TradingConfig = Field(default_factory=TradingConfig)
    futures: FuturesConfig = Field(default_factory=FuturesConfig)
    bots: BotsConfig = Field(default_factory=BotsConfig)
    ev_gate: EvGateConfig = Field(default_factory=EvGateConfig)
    streaming: StreamingConfig = Field(default_factory=StreamingConfig)
    providers: ProviderConfig = Field(default_factory=ProviderConfig)
    universe: UniverseConfig = Field(default_factory=UniverseConfig)
    analysis: AnalysisConfig = Field(default_factory=AnalysisConfig)
    ai: AIConfig = Field(default_factory=AIConfig)
    news: NewsConfig = Field(default_factory=NewsConfig)
    macro: MacroConfig = Field(default_factory=MacroConfig)
    obsidian: ObsidianConfig = Field(default_factory=ObsidianConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings,
        env_settings,
        dotenv_settings,
        file_secret_settings,
    ):
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            YamlConfigSettingsSource(settings_cls, yaml_file=CONFIG_FILE),
            file_secret_settings,
        )

    # ------------------------------------------------------------------ paths
    @staticmethod
    def resolve_path(value: str | Path) -> Path:
        path = Path(value)
        return path if path.is_absolute() else PROJECT_ROOT / path

    @property
    def database_path(self) -> Path:
        return self.resolve_path(self.storage.database_path)

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.database_path.as_posix()}"

    @property
    def parquet_dir(self) -> Path:
        return self.resolve_path(self.storage.parquet_dir)

    @property
    def raw_dir(self) -> Path:
        return self.resolve_path(self.storage.raw_dir)

    @property
    def log_path(self) -> Path:
        return self.resolve_path(self.logging.file)

    def ensure_directories(self) -> None:
        for path in (
            self.database_path.parent,
            self.parquet_dir,
            self.raw_dir,
            self.log_path.parent,
            PROJECT_ROOT / "artifacts",
        ):
            path.mkdir(parents=True, exist_ok=True)


class Secrets(BaseSettings):
    """Secrets from environment/.env. Never include these in API payloads."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    deepseek_api_key: SecretStr | None = None
    opencode_go_api_key: SecretStr | None = None
    opencode_go_base_url: str | None = None
    fred_api_key: SecretStr | None = None
    obsidian_api_key: SecretStr | None = None
    obsidian_base_url: str | None = None
    cryptopanic_token: SecretStr | None = None

    @property
    def has_deepseek(self) -> bool:
        return bool(self.deepseek_api_key and self.deepseek_api_key.get_secret_value())

    @property
    def has_opencode_go(self) -> bool:
        return bool(self.opencode_go_api_key and self.opencode_go_api_key.get_secret_value())

    @property
    def has_ai(self) -> bool:
        return self.has_opencode_go or self.has_deepseek

    @property
    def has_obsidian(self) -> bool:
        return bool(self.obsidian_api_key and self.obsidian_api_key.get_secret_value())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings


@lru_cache(maxsize=1)
def get_secrets() -> Secrets:
    return Secrets()


def clear_settings_cache() -> None:
    """Test helper: reload YAML/env after changing them."""
    get_settings.cache_clear()
    get_secrets.cache_clear()
