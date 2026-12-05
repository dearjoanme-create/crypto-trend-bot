from __future__ import annotations

import math

from bot.config import IndicatorConfig
from bot.indicators import (
    Candle,
    compute_atr,
    compute_donchian_prior_high,
    compute_donchian_prior_low,
    compute_ema,
    compute_latest_snapshot,
)


def _make_candles(prices: list[float]) -> list[Candle]:
    candles: list[Candle] = []
    base_ms = 1_700_000_000_000
    day_ms = 86_400_000
    for i, p in enumerate(prices):
        open_ms = base_ms + i * day_ms
        candles.append(
            Candle(
                date=f"2026-01-{i + 1:02d}" if i < 31 else f"2026-02-{i - 30:02d}",
                open_time_ms=open_ms,
                close_time_ms=open_ms + day_ms - 1,
                open=p + 1.0,
                high=p + 2.0,
                low=p - 2.0,
                close=p,
                volume=1000.0,
            )
        )
    return candles


def test_ema_seed_and_smoothing() -> None:
    values = [10.0, 20.0, 30.0, 40.0]
    ema = compute_ema(values, period=3)
    assert ema[0] is None
    assert ema[1] is None
    assert math.isclose(ema[2], 20.0)
    # alpha = 2 / (3 + 1) = 0.5 -> (40 - 20) * 0.5 + 20 = 30
    assert math.isclose(ema[3], 30.0)


def test_donchian_excludes_current_bar() -> None:
    candles = _make_candles([100.0, 95.0, 90.0, 50.0])
    dc_low = compute_donchian_prior_low(candles, period=3)
    dc_high = compute_donchian_prior_high(candles, period=3)
    assert dc_low[2] is None
    # Prior 3 bars are indices 0,1,2 -> lows are 98, 93, 88; bar 3's low (48) must NOT be included
    assert math.isclose(dc_low[3], 88.0)
    # Prior 3 bars highs are 102, 97, 92
    assert math.isclose(dc_high[3], 102.0)


def test_atr_constant_range() -> None:
    candles = _make_candles([100.0] * 25)
    atr = compute_atr(candles, period=14)
    assert atr[13] is None
    # Every candle has high=102, low=98, close=100 -> TR = 4.0
    assert math.isclose(atr[14], 4.0)
    assert math.isclose(atr[-1], 4.0)


def test_short_entry_signal_in_downtrend_breakdown() -> None:
    # 60 bars gently declining, then sharp breakdown below 20-day low
    prices = [200.0 - i * 1.0 for i in range(60)]
    prices.append(120.0)
    candles = _make_candles(prices)
    snap = compute_latest_snapshot(candles, IndicatorConfig())
    assert snap.ema_fast < snap.ema_slow
    assert snap.close < snap.donchian_entry_low
    assert snap.is_short_entry_signal is True
    assert snap.is_donchian_exit_signal is False
