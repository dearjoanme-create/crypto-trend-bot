from __future__ import annotations

from bot.config import BotConfig, ExecutionConfig, IndicatorConfig, RiskConfig
from bot.engine import PortfolioState, process_daily_bar
from bot.indicators import IndicatorSnapshot
from bot.notifier import build_discord_payload


def test_discord_payload_structure_and_limits() -> None:
    cfg = BotConfig(
        strategy_name="BTC+ETH+SOL+XRP 日線順勢做空模擬盤（穩健版）",
        symbols=("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"),
        timeframe="1d",
        lookback_candles=200,
        initial_capital_usdt=10000.0,
        indicators=IndicatorConfig(),
        risk=RiskConfig(),
        execution=ExecutionConfig(),
    )
    state = PortfolioState.initial(10000.0)
    snaps = {
        sym: IndicatorSnapshot(
            date="2026-12-04",
            open=100.0,
            high=102.0,
            low=98.0,
            close=99.0,
            ema_fast=95.0,
            ema_slow=105.0,
            donchian_entry_low=100.0,
            donchian_exit_high=112.0,
            atr=4.0,
        )
        for sym in cfg.symbols
    }
    summary = process_daily_bar(state, snaps, cfg)
    payload = build_discord_payload(summary, state, cfg, dry_run=True)

    assert "embeds" in payload and len(payload["embeds"]) == 1
    embed = payload["embeds"][0]
    assert "[DRY-RUN]" in embed["title"]
    assert len(embed["fields"]) == 4
    for field in embed["fields"]:
        assert len(field["value"]) <= 1024
