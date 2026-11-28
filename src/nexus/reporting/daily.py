"""Daily Markdown report for the Obsidian research vault."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from nexus.ai.memory.obsidian import ObsidianClient
from nexus.api import queries
from nexus.core.settings import Settings
from nexus.intelligence.signals import aggregate_signals
from nexus.quant.model import latest_predictions
from nexus.storage.db import Database


def daily_note_path(now: datetime | None = None) -> Path:
    stamp = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%d")
    return Path("01-Daily") / f"{stamp}.md"


def render_daily_report(settings: Settings, database: Database) -> tuple[Path, str]:
    now = datetime.now(UTC)
    stamp = now.strftime("%Y-%m-%d %H:%M UTC")
    with database.session() as session:
        rows = queries.market_rows(session, settings)
        regime = queries.market_regime(rows)
        macro = queries.macro_summary(session)
        health = queries.health(session, settings, scheduler_running=False)
        signals = aggregate_signals(session, settings, limit=8)
        news = queries.news_rows(session, limit=5, high_impact=True)
    model = latest_predictions(database)
    info = model.get("model") or {}
    metrics = (info.get("metrics") or {}).get("holdout") or {}
    backtest = (info.get("metrics") or {}).get("backtest") or {}
    account = signals["account"]

    lines = [
        "---",
        "type: daily-report",
        f"date: {now.strftime('%Y-%m-%d')}",
        f"generated_at: {stamp}",
        f"macro_regime: {macro['regime']}",
        f"market_regime: {regime['label']}",
        f"paper_equity: {account['equity']:.2f}",
        "paper_mode: true",
        "---",
        "",
        f"# NEXUS Daily — {now.strftime('%Y-%m-%d')}",
        "",
        f"Generated {stamp}. Research and paper simulation only; not financial advice.",
        "",
        "## Market regime",
        "",
        f"- Technical breadth: **{regime['label']}**",
        f"- Bull {regime['bull_pct']:.1f}% · bear {regime['bear_pct']:.1f}% · "
        f"sideways {regime['sideways_pct']:.1f}%",
        f"- High volatility: {regime['high_volatility_pct']:.1f}%",
        f"- Macro proxy regime: **{macro['regime']}**",
        "",
        "## Paper portfolio",
        "",
        f"- Equity: **${account['equity']:,.2f}**",
        f"- Cash: ${account['cash']:,.2f}",
        f"- Exposure: ${account['exposure']:,.2f}",
        f"- Day P&L: {account['daily_pnl_pct']:+.2f}%",
        f"- Unrealized P&L: ${account['unrealized_pnl']:,.2f}",
        f"- Open positions: {int(account['open_positions'])} / "
        f"{settings.trading.max_open_positions}",
        "",
        "## Risk gates",
        "",
        "| Gate | Status | Detail |",
        "|---|---|---|",
    ]
    for check in signals["checks"]:
        lines.append(f"| {check['label']} | {check['status']} | {check['detail']} |")

    lines.extend(["", "## Top signals", ""])
    if signals["rows"]:
        lines.extend(
            [
                "| Asset | Side | Score | Model P(long) | Stake | Stop |",
                "|---|---|---|---|---|---|",
            ]
        )
        for row in signals["rows"]:
            probability = (
                f"{row['prediction_probability']:.1%}"
                if row["prediction_probability"] is not None
                else "—"
            )
            lines.append(
                f"| {row['symbol']} | {row['side']} | {row['composite']:+.3f} | "
                f"{probability} | ${row['stake']:,.2f} | {row['stop_price']:.6f} |"
            )
    else:
        lines.append("- No signals available.")
    lines.extend(
        [
            "",
            "A long label requires model confirmation and a clear risk gate. "
            "Watch/avoid labels are not orders.",
            "",
            "## Prediction model",
            "",
        ]
    )
    if info:
        lines.extend(
            [
                f"- Version: `{info['version']}`",
                f"- Threshold: {info['threshold']:.2f} · horizon {info['horizon_candles']} candles",
                f"- Holdout ROC AUC: {float(metrics.get('roc_auc', 0.0)):.3f} · "
                f"Brier: {float(metrics.get('brier', 0.0)):.3f}",
                f"- Holdout rows: {info['test_rows']:,} · training rows: {info['train_rows']:,}",
            ]
        )
        if backtest.get("trade_count"):
            lines.append(
                f"- Event study: {backtest['trade_count']} trades · "
                f"win rate {float(backtest['win_rate']) * 100:.1f}% · "
                f"avg net {float(backtest['average_net_return_pct']):+.3f}%"
            )
        else:
            lines.append("- Event study: no trades cleared the threshold.")
    else:
        lines.append("- No model has been trained yet.")

    lines.extend(["", "## High-impact news", ""])
    if news:
        for item in news:
            direction = item.get("direction", "unknown")
            lines.append(
                f"- **{item['title']}** — {item['source']} · {direction} · [source]({item['url']})"
            )
    else:
        lines.append("- No high-impact events stored.")

    lines.extend(
        [
            "",
            "## Data health",
            "",
            f"- Status: **{health['status']}** · assets {health['assets']} · "
            f"candles {health['candles']:,}",
            f"- News events {health['news_events']} · derivatives "
            f"{health['derivatives_metrics']} · on-chain {health['onchain_metrics']} · "
            f"macro {health['macro_series']}",
            "",
            "## Follow-ups",
            "",
            "- [ ] Review any signal that reached the manual approval queue.",
            "- [ ] Record the verified outcome for high-impact events after their horizon.",
            "- [ ] Note any model, data, or execution issue in the system health section.",
            "",
        ]
    )
    return daily_note_path(now), "\n".join(lines)


def write_daily_report(
    client: ObsidianClient,
    settings: Settings,
    database: Database,
) -> str:
    path, markdown = render_daily_report(settings, database)
    client.write_note(str(path), markdown)
    return str(path)
