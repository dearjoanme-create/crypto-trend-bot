from __future__ import annotations

import math

from bot.config import BotConfig, ExecutionConfig, IndicatorConfig, RiskConfig
from bot.engine import PortfolioState, process_daily_bar, reset_circuit_breaker
from bot.indicators import IndicatorSnapshot


def _cfg(
    fee_rate: float = 0.0,
    slippage_rate: float = 0.0,
    max_leverage: float = 1.0,
    max_total_risk: float = 0.06,
    risk_per_trade: float = 0.015,
    cb_dd: float = 0.15,
) -> BotConfig:
    return BotConfig(
        strategy_name="Test Strategy",
        symbols=("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"),
        timeframe="1d",
        lookback_candles=200,
        initial_capital_usdt=10000.0,
        indicators=IndicatorConfig(
            donchian_entry_period=20,
            donchian_exit_period=10,
            ema_fast_period=20,
            ema_slow_period=50,
            atr_period=14,
            atr_stop_multiplier=3.0,
        ),
        risk=RiskConfig(
            risk_per_trade_pct=risk_per_trade,
            max_total_risk_pct=max_total_risk,
            max_total_leverage=max_leverage,
            circuit_breaker_drawdown_pct=cb_dd,
            min_notional_usdt=10.0,
        ),
        execution=ExecutionConfig(fee_rate=fee_rate, slippage_rate=slippage_rate),
    )


def _snap(
    date: str,
    close: float,
    *,
    open_p: float | None = None,
    high: float | None = None,
    low: float | None = None,
    ema_fast: float = 90.0,
    ema_slow: float = 100.0,
    dc_low: float = 105.0,
    dc_high: float = 120.0,
    atr: float = 5.0,
) -> IndicatorSnapshot:
    return IndicatorSnapshot(
        date=date,
        open=close if open_p is None else open_p,
        high=close + 1.0 if high is None else high,
        low=close - 1.0 if low is None else low,
        close=close,
        ema_fast=ema_fast,
        ema_slow=ema_slow,
        donchian_entry_low=dc_low,
        donchian_exit_high=dc_high,
        atr=atr,
    )


def _neutral_snaps(date: str) -> dict[str, IndicatorSnapshot]:
    return {
        sym: _snap(date, 100.0, ema_fast=105.0, ema_slow=100.0, dc_low=90.0, dc_high=110.0)
        for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT")
    }


def test_short_entry_risk_sizing_and_trailing_stop_ratchet() -> None:
    cfg = _cfg()
    state = PortfolioState.initial(10000.0)
    snaps = _neutral_snaps("2026-12-01")
    # BTC triggers short entry: close=100 < dc_low=105, ema_fast=90 < ema_slow=100, atr=5 -> stop_dist=15
    # risk_budget = 10000 * 0.015 = 150 -> qty = 150 / 15 = 10 -> notional = 1000 (0.1x leverage)
    snaps["BTCUSDT"] = _snap("2026-12-01", 100.0, low=99.0, atr=5.0, dc_low=105.0)

    s1 = process_daily_bar(state, snaps, cfg)
    assert len(state.positions) == 1
    pos = state.positions["BTCUSDT"]
    assert math.isclose(pos.qty, 10.0)
    assert math.isclose(pos.initial_stop, 115.0)
    assert math.isclose(pos.trailing_stop, 115.0)
    assert math.isclose(s1.open_risk_pct, 0.015, rel_tol=1e-4)
    assert math.isclose(s1.gross_leverage, 0.10, rel_tol=1e-4)

    # Next day drops sharply: low=85, close=88, atr=4 -> candidate stop = 85 + 3*4 = 97 < 115 -> ratchets down to 97
    snaps2 = _neutral_snaps("2026-12-02")
    snaps2["BTCUSDT"] = _snap("2026-12-02", 88.0, high=101.0, low=85.0, atr=4.0, dc_high=110.0)
    process_daily_bar(state, snaps2, cfg)
    assert math.isclose(state.positions["BTCUSDT"].trailing_stop, 97.0)

    # Next day rallies and hits trailing stop (high=98 >= 97, open=90) -> exits at 97
    snaps3 = _neutral_snaps("2026-12-03")
    snaps3["BTCUSDT"] = _snap("2026-12-03", 95.0, open_p=90.0, high=98.0, low=89.0, atr=4.0, dc_high=110.0)
    s3 = process_daily_bar(state, snaps3, cfg)
    assert "BTCUSDT" not in state.positions
    assert len(s3.closed_trades) == 1
    assert s3.closed_trades[0].exit_reason == "ATR_TRAILING_STOP"
    assert math.isclose(s3.closed_trades[0].exit_price, 97.0)
    # Profit = (100 - 97) * 10 = +30 USDT
    assert math.isclose(s3.closed_trades[0].net_pnl, 30.0)


def test_donchian_10_exit_triggers_before_atr_stop() -> None:
    cfg = _cfg()
    state = PortfolioState.initial(10000.0)
    snaps = _neutral_snaps("2026-12-01")
    snaps["ETHUSDT"] = _snap("2026-12-01", 100.0, atr=10.0, dc_low=105.0)
    process_daily_bar(state, snaps, cfg)
    assert math.isclose(state.positions["ETHUSDT"].trailing_stop, 130.0)

    # Day 2: does not hit 130 stop (high=115), but closes at 112 > dc_high=108 -> Donchian exit!
    snaps2 = _neutral_snaps("2026-12-02")
    snaps2["ETHUSDT"] = _snap("2026-12-02", 112.0, high=115.0, low=99.0, atr=10.0, dc_high=108.0)
    s2 = process_daily_bar(state, snaps2, cfg)
    assert "ETHUSDT" not in state.positions
    assert s2.closed_trades[0].exit_reason == "DONCHIAN_10_EXIT"
    assert math.isclose(s2.closed_trades[0].exit_price, 112.0)


def test_total_leverage_cap_at_1x_clamps_positions() -> None:
    cfg = _cfg(max_leverage=1.0, max_total_risk=0.06, risk_per_trade=0.015)
    state = PortfolioState.initial(10000.0)
    # Very tight ATR=1.0 -> stop_dist=3.0 -> risk sizing wants qty=150/3=50 -> notional=5000 (0.5x) per coin!
    # All 4 coins trigger on same day -> BTC gets 5000, ETH gets 5000, SOL & XRP skipped due to 1.0x leverage limit.
    snaps = {
        sym: _snap("2026-12-01", 100.0, atr=1.0, dc_low=105.0, ema_fast=90.0, ema_slow=100.0)
        for sym in cfg.symbols
    }
    summary = process_daily_bar(state, snaps, cfg)
    assert summary.gross_leverage <= 1.0 + 1e-9
    assert math.isclose(summary.gross_leverage, 1.0, rel_tol=1e-4)
    assert set(state.positions.keys()) == {"BTCUSDT", "ETHUSDT"}
    skipped = [a for a in summary.actions if a.action == "SKIP_ENTRY"]
    assert len(skipped) == 2
    assert all(a.reason == "MAX_LEVERAGE_REACHED" for a in skipped)


def test_total_concurrent_risk_cap_at_6_pct() -> None:
    # Make max_total_risk=3% with 1.5% per trade so only 2 of 4 signals can enter at full risk
    cfg = _cfg(max_leverage=1.0, max_total_risk=0.03, risk_per_trade=0.015)
    state = PortfolioState.initial(10000.0)
    # High ATR=10 -> stop_dist=30 -> qty=5 -> notional=500 (0.05x leverage), so risk cap binds first!
    snaps = {
        sym: _snap("2026-12-01", 100.0, atr=10.0, dc_low=105.0, ema_fast=90.0, ema_slow=100.0)
        for sym in cfg.symbols
    }
    summary = process_daily_bar(state, snaps, cfg)
    assert summary.open_risk_pct <= 0.03 + 1e-9
    assert set(state.positions.keys()) == {"BTCUSDT", "ETHUSDT"}
    skipped = [a for a in summary.actions if a.action == "SKIP_ENTRY"]
    assert len(skipped) == 2
    assert all(a.reason == "MAX_TOTAL_RISK_REACHED" for a in skipped)


def test_circuit_breaker_at_minus_15_pct_flattens_and_blocks_entries() -> None:
    cfg = _cfg(cb_dd=0.15)
    state = PortfolioState.initial(10000.0)
    # Open a short with large notional (1.0x leverage = 10,000 USDT) via tight ATR
    snaps1 = _neutral_snaps("2026-12-01")
    snaps1["BTCUSDT"] = _snap("2026-12-01", 100.0, atr=0.5, dc_low=105.0)
    process_daily_bar(state, snaps1, cfg)
    assert "BTCUSDT" in state.positions
    assert math.isclose(state.positions["BTCUSDT"].qty, 100.0)  # capped at 1x = 10,000U

    # Day 2: gap up to 116 -> stopped out at open=116 -> loss = -1,600 (-16% drawdown <= -15%)
    snaps2 = _neutral_snaps("2026-12-02")
    snaps2["BTCUSDT"] = _snap("2026-12-02", 116.0, open_p=116.0, high=117.0, low=115.0, atr=2.0)
    # ETH also emits a short signal on the same day, which MUST be blocked by circuit breaker
    snaps2["ETHUSDT"] = _snap("2026-12-02", 100.0, atr=5.0, dc_low=105.0)
    s2 = process_daily_bar(state, snaps2, cfg)

    assert state.circuit_breaker_active is True
    assert len(state.positions) == 0
    assert any(a.action == "CIRCUIT_BREAKER" for a in s2.actions)
    assert any(a.symbol == "ETHUSDT" and a.reason == "CIRCUIT_BREAKER_ACTIVE" for a in s2.actions)

    # Manual reset re-anchors peak equity and allows trading again
    reset_circuit_breaker(state, {sym: s.close for sym, s in snaps2.items()})
    assert state.circuit_breaker_active is False
    assert math.isclose(state.peak_equity, 8400.0)


def test_duplicate_day_is_idempotent() -> None:
    cfg = _cfg()
    state = PortfolioState.initial(10000.0)
    snaps = _neutral_snaps("2026-12-01")
    snaps["SOLUSDT"] = _snap("2026-12-01", 100.0, atr=5.0, dc_low=105.0)
    s1 = process_daily_bar(state, snaps, cfg)
    assert s1.skipped_duplicate is False
    assert len(state.positions) == 1

    s2 = process_daily_bar(state, snaps, cfg)
    assert s2.skipped_duplicate is True
    assert len(s2.actions) == 0
    assert len(state.positions) == 1
