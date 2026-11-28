"""Hard safety checks for the paper-only phase.

These are intentionally small and deterministic. No dashboard action, LLM
response, or provider payload can override them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from nexus.core.settings import Settings


class SafetyError(RuntimeError):
    """Raised when the process is configured outside the paper-only mandate."""


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def assert_paper_mode(settings: Settings) -> None:
    """Refuse to start if any live-trading flag is enabled."""
    trading = settings.trading
    if trading.mode != "paper":
        raise SafetyError(f"Trading mode must be 'paper', got {trading.mode!r}")
    if trading.live_trading_enabled:
        raise SafetyError("live_trading_enabled must remain false during the paper phase")
    if trading.leverage_enabled:
        raise SafetyError("Leverage must remain disabled during the paper phase")
    if settings.app.api_host not in LOOPBACK_HOSTS:
        raise SafetyError("The NEXUS API must bind to a loopback address")
