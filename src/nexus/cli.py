"""Command-line operations for data bootstrap and local checks."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from nexus.adapters.exchanges.binance import BinancePublicClient
from nexus.ai.memory.obsidian import ObsidianClient, ObsidianError
from nexus.ai.news_actions import NewsAIError, analyze_event
from nexus.ai.router import NewsAIAnalyzer
from nexus.core.logging import configure_logging
from nexus.core.safety import assert_paper_mode
from nexus.core.settings import Settings, get_secrets, get_settings
from nexus.ingestion.candles import download_asset_candles
from nexus.ingestion.derivatives import refresh_derivatives
from nexus.ingestion.macro import refresh_macro
from nexus.ingestion.news import run_news_cycle
from nexus.ingestion.onchain import refresh_onchain
from nexus.ingestion.universe import (
    UniverseAsset,
    fetch_universe,
    load_universe_json,
    save_universe_json,
)
from nexus.intelligence.signals import aggregate_signals, risk_checks
from nexus.intelligence.technical.features import compute_features, summarize
from nexus.quant.model import train_and_predict, train_directional
from nexus.reporting.daily import render_daily_report, write_daily_report
from nexus.reporting.notes import write_event_note
from nexus.storage.db import Database
from nexus.storage.models import NewsEvent, NewsEventAsset
from nexus.storage.repositories import (
    add_event,
    add_snapshots,
    deactivate_missing_assets,
    get_assets,
    health_summary,
    load_candles,
    upsert_assets,
)

logger = logging.getLogger("nexus.cli")


def _client(settings: Settings) -> BinancePublicClient:
    return BinancePublicClient(
        settings.providers.binance_base_url,
        timeout=settings.providers.request_timeout_seconds,
        max_retries=settings.providers.max_retries,
        min_interval_seconds=settings.providers.min_request_interval_seconds,
    )


def _database(settings: Settings) -> Database:
    database = Database(settings.database_url)
    database.create_all()
    return database


def command_init_db(settings: Settings, _args: argparse.Namespace) -> int:
    database = _database(settings)
    database.dispose()
    print(f"Database initialised: {settings.database_path}")
    return 0


def command_refresh_universe(settings: Settings, _args: argparse.Namespace) -> int:
    database = _database(settings)
    with _client(settings) as client:
        universe = fetch_universe(client, settings)
    observed = datetime.now(UTC)
    with database.session() as session:
        upsert_assets(session, [asset.as_db_row() for asset in universe])
        deactivate_missing_assets(session, [asset.symbol for asset in universe])
        add_snapshots(session, [asset.as_snapshot_row(observed) for asset in universe])
        add_event(
            session,
            component="universe",
            event_type="refresh",
            message=f"Universe refreshed with {len(universe)} assets",
        )
    path = save_universe_json(settings, universe)
    database.dispose()
    print(f"Universe: {len(universe)} assets -> {path}")
    for asset in universe[:10]:
        print(
            f"  {asset.rank:>2}. {asset.symbol:<12} "
            f"vol={asset.quote_volume / 1e6:>8.1f}M  spread={asset.spread_bps:>6.2f}bps"
        )
    if len(universe) > 10:
        print(f"  ... {len(universe) - 10} more")
    return 0


def _resolve_universe(settings: Settings, limit: int | None) -> list[UniverseAsset]:
    universe = load_universe_json(settings)
    if not universe:
        logger.info("No cached universe; fetching from Binance")
        with _client(settings) as client:
            universe = fetch_universe(client, settings)
        save_universe_json(settings, universe)
    return universe[:limit] if limit else universe


def command_download(settings: Settings, args: argparse.Namespace) -> int:
    database = _database(settings)
    universe = _resolve_universe(settings, args.limit)
    if not universe:
        print("No universe available. Run refresh-universe first.", file=sys.stderr)
        database.dispose()
        return 2
    timeframes = args.timeframes or settings.analysis.timeframes
    if getattr(args, "missing", False):
        with database.session() as session:
            universe = [
                asset
                for asset in universe
                if any(
                    load_candles(session, asset.symbol, timeframe, limit=1).empty
                    for timeframe in timeframes
                )
            ]
        if not universe:
            print("No missing asset/timeframe series.")
            database.dispose()
            return 0
    reports = []
    with _client(settings) as client:
        for asset in universe:
            reports.extend(
                download_asset_candles(
                    client,
                    settings,
                    database,
                    asset,
                    timeframes,
                    days=args.days,
                )
            )
    database.dispose()
    clean = sum(1 for report in reports if report.is_clean)
    print(
        f"Downloaded {len(reports)} asset/timeframe series "
        f"({clean} clean, {len(reports) - clean} flagged) for {len(universe)} assets."
    )
    return 0


def command_futures_data(settings: Settings, args: argparse.Namespace) -> int:
    """Download the fast candles used by the paper-futures watchlist."""
    database = _database(settings)
    universe = _resolve_universe(settings, None)
    wanted = set(settings.futures.symbols)
    if wanted:
        universe = [asset for asset in universe if asset.symbol in wanted]
    if not universe:
        print("No futures watchlist assets found in the universe.", file=sys.stderr)
        database.dispose()
        return 2
    timeframes = args.timeframes or [settings.futures.timeframe]
    reports = []
    with _client(settings) as client:
        for asset in universe:
            reports.extend(
                download_asset_candles(
                    client,
                    settings,
                    database,
                    asset,
                    timeframes,
                    days=args.days,
                )
            )
    database.dispose()
    clean = sum(1 for report in reports if report.is_clean)
    print(
        f"Downloaded {len(reports)} futures asset/timeframe series "
        f"({clean} clean, {len(reports) - clean} flagged) for {len(universe)} assets."
    )
    return 0


def feature_path(settings: Settings, symbol: str, timeframe: str) -> Path:
    safe = symbol.replace("/", "_").replace(":", "_")
    return settings.parquet_dir / "features" / safe / f"{timeframe}.parquet"


def command_features(settings: Settings, args: argparse.Namespace) -> int:
    database = _database(settings)
    timeframes = args.timeframes or settings.analysis.timeframes
    summaries = []
    with database.session() as session:
        assets = get_assets(session)
    if args.limit:
        assets = assets[: args.limit]

    for asset in assets:
        for timeframe in timeframes:
            with database.session() as session:
                frame = load_candles(session, asset.symbol, timeframe)
            if frame.empty:
                logger.warning("No candles for %s %s; skipping features", asset.symbol, timeframe)
                continue
            features = compute_features(
                frame, timeframe, feature_version=settings.analysis.feature_version
            )
            path = feature_path(settings, asset.symbol, timeframe)
            path.parent.mkdir(parents=True, exist_ok=True)
            features.to_parquet(path, index=False, compression="zstd")
            summaries.append(
                {
                    "symbol": asset.symbol,
                    "timeframe": timeframe,
                    "rows": int(len(features)),
                    "summary": summarize(features),
                    "path": str(path),
                }
            )
    output = settings.parquet_dir.parent / "processed" / "feature_summary.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(summaries, indent=2, default=str), encoding="utf-8")
    database.dispose()
    print(f"Computed {len(summaries)} feature series -> {output}")
    return 0


def command_health(settings: Settings, _args: argparse.Namespace) -> int:
    database = _database(settings)
    with database.session() as session:
        summary = health_summary(session)
        event_rows = []
        from nexus.storage.repositories import recent_events

        for event in recent_events(session, 5):
            event_rows.append(
                {
                    "component": event.component,
                    "severity": event.severity,
                    "message": event.message,
                    "timestamp": event.timestamp.isoformat()
                    if hasattr(event.timestamp, "isoformat")
                    else str(event.timestamp),
                }
            )
    database.dispose()
    payload = {
        "database": str(settings.database_path),
        "assets": summary["assets"],
        "candles": summary["candles"],
        "by_timeframe": summary["by_timeframe"],
        "snapshots": summary["snapshots"],
        "recent_events": event_rows,
    }
    print(json.dumps(payload, indent=2, default=str))
    return 0


def command_snapshots(settings: Settings, _args: argparse.Namespace) -> int:
    from nexus.core.scheduler import MarketScheduler

    database = _database(settings)
    scheduler = MarketScheduler(settings, database)
    count = scheduler.refresh_snapshots()
    database.dispose()
    print(f"Stored {count} market snapshots")
    return 0


def command_news(settings: Settings, args: argparse.Namespace) -> int:
    database = _database(settings)
    analyzer = None
    if settings.ai.enabled and not getattr(args, "no_ai", False):
        analyzer = NewsAIAnalyzer(settings, database)
        if not analyzer.enabled:
            print("AI is configured but disabled (missing key/base URL or budget).")
    stats = run_news_cycle(
        settings,
        database,
        ai_analyzer=analyzer,
        max_items=getattr(args, "limit", None),
    )
    database.dispose()
    print(json.dumps(stats, indent=2))
    return 0


def command_news_ai(settings: Settings, args: argparse.Namespace) -> int:
    database = _database(settings)
    analyzed = 0
    failed = 0
    candidates = 0
    try:
        with database.session() as session:
            query = session.query(NewsEvent).order_by(NewsEvent.published_at.desc())
            if not args.include_low_impact:
                query = query.filter(NewsEvent.is_high_impact.is_(True))
            events = query.filter(NewsEvent.analysis_status != "ai").limit(args.limit).all()
            candidates = len(events)
            work = [
                (
                    event.event_id,
                    event.title,
                    [
                        row.asset
                        for row in session.query(NewsEventAsset)
                        .filter(NewsEventAsset.event_id == event.event_id)
                        .all()
                    ],
                )
                for event in events
            ]
        for event_id, title, assets in work:
            try:
                analyze_event(settings, database, event_id, assets)
                analyzed += 1
                print(f"[ai] analyzed {event_id}: {title[:70]}")
            except NewsAIError as exc:
                failed += 1
                print(f"[ai] skipped {event_id}: {exc}")
                if "budget" in str(exc).lower() or "not configured" in str(exc).lower():
                    break
    finally:
        database.dispose()
    print(json.dumps({"analyzed": analyzed, "failed": failed, "candidates": candidates}))
    return 0


def command_derivatives(settings: Settings, _args: argparse.Namespace) -> int:
    database = _database(settings)
    stats = refresh_derivatives(settings, database)
    database.dispose()
    print(json.dumps(stats, indent=2))
    return 0


def command_onchain(settings: Settings, _args: argparse.Namespace) -> int:
    database = _database(settings)
    stats = refresh_onchain(settings, database)
    database.dispose()
    print(json.dumps(stats, indent=2))
    return 0


def command_macro(settings: Settings, _args: argparse.Namespace) -> int:
    database = _database(settings)
    stats = refresh_macro(settings, database)
    database.dispose()
    print(json.dumps(stats, indent=2))
    return 0


def _obsidian_client(settings: Settings, base_url: str | None = None) -> ObsidianClient:
    secrets = get_secrets()
    if not secrets.has_obsidian or secrets.obsidian_api_key is None:
        raise ObsidianError("OBSIDIAN_API_KEY is not set in .env")
    url = base_url or secrets.obsidian_base_url or settings.obsidian.base_url
    return ObsidianClient(
        secrets.obsidian_api_key.get_secret_value(),
        base_url=url,
        verify_tls=settings.obsidian.verify_tls,
    )


def command_obsidian_health(settings: Settings, args: argparse.Namespace) -> int:
    try:
        with _obsidian_client(settings, getattr(args, "base_url", None)) as client:
            ok = client.health()
    except (ObsidianError, ValueError) as exc:
        print(f"[obsidian] {exc}")
        return 2
    print(f"[obsidian] healthy={ok}")
    return 0 if ok else 1


def command_obsidian_note(settings: Settings, args: argparse.Namespace) -> int:
    database = _database(settings)
    try:
        with database.session() as session:
            event = session.get(NewsEvent, args.event_id)
            if event is None:
                print(f"Unknown news event: {args.event_id}")
                return 2
            assets = [
                row.asset
                for row in session.query(NewsEventAsset)
                .filter(NewsEventAsset.event_id == args.event_id)
                .all()
            ]
            try:
                with _obsidian_client(settings, getattr(args, "base_url", None)) as client:
                    path = write_event_note(client, event, assets)
            except (ObsidianError, ValueError) as exc:
                print(f"[obsidian] {exc}")
                return 2
    finally:
        database.dispose()
    print(f"[obsidian] wrote {path}")
    return 0


def command_train(settings: Settings, args: argparse.Namespace) -> int:
    database = _database(settings)
    stats = train_and_predict(
        settings,
        database,
        horizon=args.horizon,
        threshold=args.threshold,
    )
    database.dispose()
    print(json.dumps(stats, indent=2, default=str))
    return 0


def command_train_directional(settings: Settings, args: argparse.Namespace) -> int:
    database = _database(settings)
    stats = train_directional(
        settings,
        database,
        horizon=args.horizon,
        min_barrier=args.barrier,
    )
    database.dispose()
    print(json.dumps(stats, indent=2, default=str))
    return 0


def command_backtest_bots(settings: Settings, args: argparse.Namespace) -> int:
    from nexus.execution.bot_backtest import run_bot_backtest

    database = _database(settings)
    result = run_bot_backtest(settings, database, model_version=args.model_version)
    database.dispose()
    print(
        json.dumps(
            {
                "model_version": result["model_version"],
                "holdout_start": result["holdout_start"],
                "holdout_end": result["holdout_end"],
                "bots": [
                    {
                        "key": bot["key"],
                        "equity": bot["equity"],
                        "net_profit": bot["net_profit"],
                        "return_pct": bot["return_pct"],
                        "win_rate": bot["win_rate"],
                        "profit_factor": bot["profit_factor"],
                        "max_drawdown_pct": bot["max_drawdown_pct"],
                        "trades": bot["trades"],
                    }
                    for bot in result["bots"]
                ],
            },
            indent=2,
        )
    )
    return 0


def command_obsidian_daily(settings: Settings, args: argparse.Namespace) -> int:
    database = _database(settings)
    try:
        try:
            with _obsidian_client(settings, getattr(args, "base_url", None)) as client:
                path = write_daily_report(client, settings, database)
        except (ObsidianError, ValueError) as exc:
            print(f"[obsidian] {exc}")
            return 2
    finally:
        database.dispose()
    print(f"[obsidian] wrote {path}")
    return 0


def command_signals(settings: Settings, args: argparse.Namespace) -> int:
    database = _database(settings)
    try:
        with database.session() as session:
            result = aggregate_signals(session, settings, limit=args.limit)
    finally:
        database.dispose()
    print(json.dumps(result, indent=2, default=str))
    return 0


def command_risk(settings: Settings, args: argparse.Namespace) -> int:
    database = _database(settings)
    try:
        with database.session() as session:
            checks, account, positions = risk_checks(session, settings)
    finally:
        database.dispose()
    print(
        json.dumps(
            {
                "checks": checks,
                "account": account,
                "open_symbols": [position.symbol for position in positions],
            },
            indent=2,
            default=str,
        )
    )
    return 0


def command_daily_preview(settings: Settings, args: argparse.Namespace) -> int:
    database = _database(settings)
    try:
        path, markdown = render_daily_report(settings, database)
    finally:
        database.dispose()
    if args.write:
        resolved = settings.resolve_path(str(path))
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(markdown, encoding="utf-8")
        print(f"[daily] wrote {resolved}")
    else:
        print(markdown)
    return 0


def command_bootstrap(settings: Settings, args: argparse.Namespace) -> int:
    for command, namespace in (
        (command_init_db, args),
        (command_refresh_universe, args),
        (command_download, args),
        (command_features, args),
        (command_health, args),
    ):
        result = command(settings, namespace)
        if result != 0:
            return result
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nexus",
        description="NEXUS Crypto AI local operations",
    )
    parser.add_argument("--log-level", default="INFO", help="DEBUG, INFO, WARNING, ERROR")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Create the SQLite schema")
    sub.add_parser("refresh-universe", help="Build the top-N Binance universe")
    sub.add_parser("snapshots", help="Fetch current tickers once")
    sub.add_parser("health", help="Print database and data-health summary")
    news = sub.add_parser("news", help="Fetch and classify free RSS news")
    news.add_argument("--limit", type=int, default=None, help="Limit entries this cycle")
    news.add_argument("--no-ai", action="store_true", help="Rules only; skip LLM calls")
    news_ai = sub.add_parser("news-ai", help="Run AI analysis on existing news events")
    news_ai.add_argument("--limit", type=int, default=5)
    news_ai.add_argument(
        "--include-low-impact",
        action="store_true",
        help="Analyze all unanalysed events, not only high-impact ones",
    )
    sub.add_parser("derivatives", help="Fetch Binance public futures metrics")
    sub.add_parser("onchain", help="Fetch free BTC/ETH on-chain metrics")
    sub.add_parser("macro", help="Fetch free DXY/SPX/US10Y macro proxies")

    obsidian_health = sub.add_parser("obsidian-health", help="Check the local Obsidian REST API")
    obsidian_health.add_argument("--base-url", default=None, help="Override API base URL")
    obsidian_note = sub.add_parser("obsidian-note", help="Write one news event to the vault")
    obsidian_note.add_argument("--event-id", required=True)
    obsidian_note.add_argument("--base-url", default=None, help="Override API base URL")
    obsidian_daily = sub.add_parser("obsidian-daily", help="Write the daily report to the vault")
    obsidian_daily.add_argument("--base-url", default=None, help="Override API base URL")

    signals = sub.add_parser("signals", help="Print the aggregated signal table")
    signals.add_argument("--limit", type=int, default=12)
    sub.add_parser("risk", help="Print paper-account risk gates")
    daily_preview = sub.add_parser("daily-preview", help="Render the daily report in Markdown")
    daily_preview.add_argument(
        "--write", action="store_true", help="Write the report into the project"
    )

    train = sub.add_parser("train", help="Train the XGBoost prediction baseline")
    train.add_argument("--horizon", type=int, default=8, help="Forward horizon in candles")
    train.add_argument("--threshold", type=float, default=0.55, help="Long probability threshold")
    train_dir = sub.add_parser("train-directional", help="Train the 3-class long/short 1m model")
    train_dir.add_argument("--horizon", type=int, default=15)
    train_dir.add_argument("--barrier", type=float, default=0.003)
    backtest_bots = sub.add_parser(
        "backtest-bots", help="Compare the three bot strategies on the model holdout"
    )
    backtest_bots.add_argument("--model-version", default=None)

    download = sub.add_parser("download", help="Download historical candles")
    download.add_argument("--days", type=int, default=None)
    download.add_argument("--timeframes", nargs="+", default=None)
    download.add_argument("--limit", type=int, default=None, help="Limit the number of assets")
    download.add_argument(
        "--missing",
        action="store_true",
        help="Only download assets with at least one missing timeframe",
    )

    futures_data = sub.add_parser(
        "futures-data",
        help="Download the 5m candles used by the paper-futures watchlist",
    )
    futures_data.add_argument("--days", type=int, default=7)
    futures_data.add_argument("--timeframes", nargs="+", default=None)

    features = sub.add_parser("features", help="Compute technical features to Parquet")
    features.add_argument("--timeframes", nargs="+", default=None)
    features.add_argument("--limit", type=int, default=None)

    bootstrap = sub.add_parser("bootstrap", help="init-db, universe, candles, features, health")
    bootstrap.add_argument("--days", type=int, default=None)
    bootstrap.add_argument("--timeframes", nargs="+", default=None)
    bootstrap.add_argument("--limit", type=int, default=None)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()
    assert_paper_mode(settings)
    configure_logging(settings)
    if args.log_level:
        logging.getLogger().setLevel(getattr(logging, args.log_level.upper(), logging.INFO))
    if getattr(args, "days", None) is None:
        args.days = settings.analysis.history_days

    handlers = {
        "init-db": command_init_db,
        "refresh-universe": command_refresh_universe,
        "download": command_download,
        "futures-data": command_futures_data,
        "features": command_features,
        "health": command_health,
        "snapshots": command_snapshots,
        "news": command_news,
        "news-ai": command_news_ai,
        "derivatives": command_derivatives,
        "onchain": command_onchain,
        "macro": command_macro,
        "obsidian-health": command_obsidian_health,
        "obsidian-note": command_obsidian_note,
        "obsidian-daily": command_obsidian_daily,
        "signals": command_signals,
        "risk": command_risk,
        "daily-preview": command_daily_preview,
        "train": command_train,
        "train-directional": command_train_directional,
        "backtest-bots": command_backtest_bots,
        "bootstrap": command_bootstrap,
    }
    try:
        return handlers[args.command](settings, args)
    except Exception as exc:  # CLI boundary: print a clean error, keep the traceback in logs
        logger.exception("Command failed: %s", args.command)
        print(f"[nexus] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
