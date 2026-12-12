from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from pathlib import Path

from bot.config import BotConfig
from bot.engine import DailySummary, process_daily_bar, reset_circuit_breaker
from bot.indicators import IndicatorSnapshot, compute_indicator_series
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


def select_pending_dates(
    common_dates: list[str],
    last_processed_date: str | None,
    force: bool = False,
) -> list[str]:
    """Select closed UTC daily dates to process sequentially (auto catch-up on missed days)."""
    if not common_dates:
        raise ValueError("No overlapping indicator dates available across symbols.")
    if force or last_processed_date is None:
        return [common_dates[-1]]
    pending = [d for d in common_dates if d > last_processed_date]
    return pending if pending else [common_dates[-1]]


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    cfg = BotConfig.from_file(Path(args.config))
    store = StateStore(Path(args.state_dir))
    state = store.load_state(cfg.initial_capital_usdt)

    per_symbol_series: dict[str, dict[str, IndicatorSnapshot]] = {}
    data_sources: dict[str, str] = {}
    for sym in cfg.symbols:
        candles, source = fetch_closed_daily_candles(
            symbol=sym,
            limit=cfg.lookback_candles,
            interval=cfg.timeframe,
        )
        series = compute_indicator_series(candles, cfg.indicators)
        valid = {snap.date: snap for snap in series if snap is not None}
        if not valid:
            raise ValueError(f"Not enough candles ({len(candles)}) to compute indicators for {sym}.")
        per_symbol_series[sym] = valid
        data_sources[sym] = source

    common_dates = sorted(
        set.intersection(*(set(m.keys()) for m in per_symbol_series.values()))
    )
    target_dates = select_pending_dates(
        common_dates,
        state.last_processed_date,
        force=args.force,
    )

    if len(target_dates) > 1:
        print(
            f"[INFO] Catching up {len(target_dates)} missed daily bars: "
            f"{target_dates[0]} -> {target_dates[-1]}"
        )

    first_snaps = {sym: per_symbol_series[sym][target_dates[0]] for sym in cfg.symbols}
    if args.reset_circuit_breaker:
        if state.circuit_breaker_active:
            print("[INFO] Resetting active circuit breaker and re-anchoring peak equity.")
            reset_circuit_breaker(
                state,
                {sym: snap.close for sym, snap in first_snaps.items()},
            )
        else:
            print("[INFO] Circuit breaker is not active; nothing to reset.")

    summaries: list[DailySummary] = []
    for dt in target_dates:
        day_snaps = {sym: per_symbol_series[sym][dt] for sym in cfg.symbols}
        summaries.append(process_daily_bar(state, day_snaps, cfg, force=args.force))

    latest_summary = summaries[-1]
    if len(summaries) > 1:
        merged_actions = [a for s in summaries for a in s.actions]
        merged_trades = [t for s in summaries for t in s.closed_trades]
        report_summary = replace(
            latest_summary,
            actions=merged_actions,
            closed_trades=merged_trades,
        )
    else:
        report_summary = latest_summary

    if not args.dry_run:
        store.save_state(state)
        for s in summaries:
            if not s.skipped_duplicate:
                store.append_trades(s.closed_trades)
                store.upsert_equity_row(s)
        report_md = store.write_markdown_report(report_summary, state, cfg, data_sources)
    else:
        report_md = (
            f"[DRY-RUN] Date={report_summary.date} Equity={report_summary.equity:,.2f} USDT "
            f"DD={report_summary.drawdown_pct * 100:.2f}% Leverage={report_summary.gross_leverage:.2f}x "
            f"OpenRisk={report_summary.open_risk_pct * 100:.2f}% Actions={len(report_summary.actions)}"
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
        report_summary,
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
