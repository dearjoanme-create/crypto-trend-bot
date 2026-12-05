from __future__ import annotations

import argparse
from pathlib import Path

from bot.config import BotConfig
from bot.engine import PortfolioState, TradeRecord, process_daily_bar
from bot.indicators import IndicatorSnapshot, compute_indicator_series
from bot.market_data import fetch_closed_daily_candles


def run_backtest(cfg: BotConfig, days: int = 365) -> None:
    fetch_limit = min(days + 80, 1000)
    per_symbol_series: dict[str, dict[str, IndicatorSnapshot]] = {}
    for sym in cfg.symbols:
        candles, source = fetch_closed_daily_candles(
            symbol=sym,
            limit=fetch_limit,
            interval=cfg.timeframe,
        )
        series = compute_indicator_series(candles, cfg.indicators)
        per_symbol_series[sym] = {
            snap.date: snap for snap in series if snap is not None
        }
        print(f"Loaded {len(candles)} closed candles for {sym} ({source})")

    common_dates = sorted(
        set.intersection(*(set(m.keys()) for m in per_symbol_series.values()))
    )[-days:]
    if not common_dates:
        raise RuntimeError("No overlapping indicator dates available for backtest.")

    state = PortfolioState.initial(cfg.initial_capital_usdt)
    all_trades: list[TradeRecord] = []
    max_drawdown = 0.0
    max_leverage = 0.0
    max_open_risk = 0.0

    for dt in common_dates:
        day_snaps = {sym: per_symbol_series[sym][dt] for sym in cfg.symbols}
        summary = process_daily_bar(state, day_snaps, cfg)
        all_trades.extend(summary.closed_trades)
        max_drawdown = min(max_drawdown, summary.drawdown_pct)
        max_leverage = max(max_leverage, summary.gross_leverage)
        max_open_risk = max(max_open_risk, summary.open_risk_pct)

    win_rate = (
        (state.winning_trades_count / state.closed_trades_count) * 100
        if state.closed_trades_count
        else 0.0
    )
    print("\n=== Backtest Summary ===")
    print(f"Period          : {common_dates[0]} -> {common_dates[-1]} ({len(common_dates)} days)")
    print(f"Initial Capital : {cfg.initial_capital_usdt:,.2f} USDT")
    print(f"Final Equity    : {summary.equity:,.2f} USDT ({summary.total_return_pct * 100:+.2f}%)")
    print(f"Max Drawdown    : {max_drawdown * 100:.2f}% (Circuit Breaker: {state.circuit_breaker_active})")
    print(f"Max Leverage    : {max_leverage:.2f}x (Limit: {cfg.risk.max_total_leverage:.2f}x)")
    print(f"Max Open Risk   : {max_open_risk * 100:.2f}% (Limit: {cfg.risk.max_total_risk_pct * 100:.1f}%)")
    print(f"Closed Trades   : {state.closed_trades_count} (Win Rate: {win_rate:.1f}%)")
    print(f"Open Positions  : {len(state.positions)}")
    print(f"Total Fees Paid : {state.total_fees_paid:,.2f} USDT")


def main() -> int:
    parser = argparse.ArgumentParser(description="Backtest crypto-trend-bot strategy")
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--days", type=int, default=365)
    args = parser.parse_args()
    cfg = BotConfig.from_file(Path(args.config))
    run_backtest(cfg, days=args.days)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
