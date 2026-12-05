from __future__ import annotations

from bot.config import (
    BotConfig,
    ExecutionConfig,
    IndicatorConfig,
    NotificationConfig,
    RiskConfig,
)
from bot.engine import PortfolioState, process_daily_bar
from bot.indicators import IndicatorSnapshot
from bot.notifier import build_discord_payload


def _base_cfg(trade_mention: str = "@everyone") -> BotConfig:
    return BotConfig(
        strategy_name="BTC+ETH+SOL+XRP 日線順勢做空模擬盤（穩健版）",
        symbols=("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"),
        timeframe="1d",
        lookback_candles=200,
        initial_capital_usdt=10000.0,
        indicators=IndicatorConfig(),
        risk=RiskConfig(),
        execution=ExecutionConfig(),
        notifications=NotificationConfig(trade_mention=trade_mention),
    )


def _neutral_snaps(date: str = "2026-12-04") -> dict[str, IndicatorSnapshot]:
    return {
        sym: IndicatorSnapshot(
            date=date,
            open=100.0,
            high=102.0,
            low=98.0,
            close=100.0,
            ema_fast=105.0,
            ema_slow=100.0,
            donchian_entry_low=90.0,
            donchian_exit_high=112.0,
            atr=4.0,
        )
        for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT")
    }


def test_discord_payload_structure_and_limits() -> None:
    cfg = _base_cfg()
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
    # Entry actions occurred -> @everyone mention alert must be present
    assert "@everyone" in payload["content"]
    assert "[DRY-RUN]" in payload["content"]
    assert "開空 BTC, ETH, SOL, XRP" in payload["content"]
    assert "everyone" in payload["allowed_mentions"]["parse"]


def test_discord_no_mention_when_no_trade_or_only_skip() -> None:
    cfg = _base_cfg()
    state = PortfolioState.initial(10000.0)

    # Normal day with zero signals -> silent (no content mention)
    summary_quiet = process_daily_bar(state, _neutral_snaps("2026-12-01"), cfg)
    payload_quiet = build_discord_payload(summary_quiet, state, cfg)
    assert "content" not in payload_quiet
    assert payload_quiet["allowed_mentions"] == {"parse": []}

    # Circuit breaker already active, entry signal is skipped -> SKIP_ENTRY only -> no mention
    state.circuit_breaker_active = True
    snaps_skip = _neutral_snaps("2026-12-02")
    snaps_skip["BTCUSDT"] = IndicatorSnapshot(
        date="2026-12-02",
        open=100.0,
        high=101.0,
        low=98.0,
        close=99.0,
        ema_fast=95.0,
        ema_slow=105.0,
        donchian_entry_low=100.0,
        donchian_exit_high=112.0,
        atr=4.0,
    )
    summary_skip = process_daily_bar(state, snaps_skip, cfg)
    assert any(a.action == "SKIP_ENTRY" for a in summary_skip.actions)
    payload_skip = build_discord_payload(summary_skip, state, cfg)
    assert "content" not in payload_skip
    assert payload_skip["allowed_mentions"] == {"parse": []}


def test_discord_mention_on_exit_and_circuit_breaker() -> None:
    cfg = _base_cfg()
    state = PortfolioState.initial(10000.0)

    # Day 1: open BTC short
    snaps1 = _neutral_snaps("2026-12-01")
    snaps1["BTCUSDT"] = IndicatorSnapshot(
        date="2026-12-01",
        open=100.0,
        high=101.0,
        low=99.0,
        close=100.0,
        ema_fast=90.0,
        ema_slow=100.0,
        donchian_entry_low=105.0,
        donchian_exit_high=115.0,
        atr=0.5,
    )
    process_daily_bar(state, snaps1, cfg)

    # Day 2: gap up triggers stop & -15% circuit breaker
    snaps2 = _neutral_snaps("2026-12-02")
    snaps2["BTCUSDT"] = IndicatorSnapshot(
        date="2026-12-02",
        open=116.0,
        high=117.0,
        low=115.0,
        close=116.0,
        ema_fast=95.0,
        ema_slow=100.0,
        donchian_entry_low=90.0,
        donchian_exit_high=115.0,
        atr=2.0,
    )
    summary2 = process_daily_bar(state, snaps2, cfg)
    payload2 = build_discord_payload(summary2, state, cfg)
    assert payload2["content"].startswith("@everyone")
    assert "熔斷觸發" in payload2["content"]
    assert "平空 BTC" in payload2["content"]


def test_discord_mention_override_and_disable() -> None:
    cfg = _base_cfg(trade_mention="@everyone")
    state = PortfolioState.initial(10000.0)
    snaps = _neutral_snaps("2026-12-04")
    snaps["SOLUSDT"] = IndicatorSnapshot(
        date="2026-12-04",
        open=100.0,
        high=101.0,
        low=98.0,
        close=99.0,
        ema_fast=95.0,
        ema_slow=105.0,
        donchian_entry_low=100.0,
        donchian_exit_high=112.0,
        atr=4.0,
    )
    summary = process_daily_bar(state, snaps, cfg)

    # Empty env string falls back to config (@everyone)
    p_empty = build_discord_payload(summary, state, cfg, mention_override="")
    assert p_empty["content"].startswith("@everyone")

    # Custom user ID override
    p_user = build_discord_payload(summary, state, cfg, mention_override="<@123456789>")
    assert p_user["content"].startswith("<@123456789>")
    assert "users" in p_user["allowed_mentions"]["parse"]

    # Explicit disable via "none"
    p_off = build_discord_payload(summary, state, cfg, mention_override="none")
    assert "content" not in p_off
    assert p_off["allowed_mentions"] == {"parse": []}
