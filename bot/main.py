from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from bot.config import BotConfig
from bot.engine import process_daily_bar, reset_circuit_breaker
from bot.indicators import IndicatorSnapshot, compute_latest_snapshot
from bot.market_data import fetch_closed_daily_candles
from bot.notifier import build_discord_payload, send_discord_webhook
from bot.storage import StateStore


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BTC+ETH+SOL+XRP Daily Short Trend-Following Paper Trading Bot"
    )
    parser.add_argument(
        "--config",
        default="config.json",
        help="Path to strategy config JSON (default: config.json)",
    )
    parser.add_argument(
        "--state-dir",
        default="state",
        help="Directory for persisted portfolio state and logs (default: state)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run calculation without writing state files (Discord notification only sent if webhook is set and --no-notify is not used)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Process latest daily bar even if its UTC date was already processed",
    )
    parser.add_argument(
        "--no-notify",
        action="store_true",
        help="Skip sending Discord webhook notification",
    )
    parser.add_argument(
        "--require-discord",
        action="store_true",
        help="Exit non-zero if DISCORD_WEBHOOK_URL is not configured",
    )
    parser.add_argument(
        "--reset-circuit-breaker",
        action="store_true",
        help="Manually reset an active circuit breaker and re-anchor peak equity before running",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    cfg = BotConfig.from_file(Path(args.config))
    store = StateStore(Path(args.state_dir))
    state = store.load_state(cfg.initial_capital_usdt)

    snapshots: dict[str, IndicatorSnapshot] = {}
    data_sources: dict[str, str] = {}
    for sym in cfg.symbols:
        candles, source = fetch_closed_daily_candles(
            symbol=sym,
            limit=cfg.lookback_candles,
            interval=cfg.timeframe,
        )
        snapshots[sym] = compute_latest_snapshot(candles, cfg.indicators)
        data_sources[sym] = source

    mark_prices = {sym: snap.close for sym, snap in snapshots.items()}

    if args.reset_circuit_breaker:
        if state.circuit_breaker_active:
            print("[INFO] Resetting active circuit breaker and re-anchoring peak equity.")
            reset_circuit_breaker(state, mark_prices)
        else:
            print("[INFO] Circuit breaker is not active; nothing to reset.")

    summary = process_daily_bar(state, snapshots, cfg, force=args.force)

    if not args.dry_run:
        store.save_state(state)
        if not summary.skipped_duplicate:
            store.append_trades(summary.closed_trades)
            store.upsert_equity_row(summary)
        report_md = store.write_markdown_report(summary, state, cfg, data_sources)
    else:
        report_md = (
            f"[DRY-RUN] Date={summary.date} Equity={summary.equity:,.2f} USDT "
            f"DD={summary.drawdown_pct * 100:.2f}% Leverage={summary.gross_leverage:.2f}x "
            f"OpenRisk={summary.open_risk_pct * 100:.2f}% Actions={len(summary.actions)}"
        )

    print(report_md)

    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if args.no_notify:
        print("[INFO] --no-notify set; skipped Discord notification.")
        return 0

    if not webhook_url:
        msg = "[WARN] DISCORD_WEBHOOK_URL is not set; skipped Discord notification."
        if args.require_discord:
            print(msg.replace("[WARN]", "[ERROR]"), file=sys.stderr)
            return 1
        print(msg)
        return 0

    mention_override = os.environ.get("DISCORD_MENTION")
    payload = build_discord_payload(
        summary,
        state,
        cfg,
        dry_run=args.dry_run,
        mention_override=mention_override,
    )
    send_discord_webhook(webhook_url, payload)
    print("[INFO] Discord notification sent successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
