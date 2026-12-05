from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from bot.config import IndicatorConfig


@dataclass(frozen=True)
class Candle:
    date: str  # YYYY-MM-DD (UTC open date)
    open_time_ms: int
    close_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class IndicatorSnapshot:
    date: str
    open: float
    high: float
    low: float
    close: float
    ema_fast: float
    ema_slow: float
    donchian_entry_low: float  # Prior N-day lowest low (shifted by 1 bar)
    donchian_exit_high: float  # Prior M-day highest high (shifted by 1 bar)
    atr: float

    @property
    def is_downtrend(self) -> bool:
        return self.ema_fast < self.ema_slow

    @property
    def is_short_entry_signal(self) -> bool:
        return self.is_downtrend and self.close < self.donchian_entry_low

    @property
    def is_donchian_exit_signal(self) -> bool:
        return self.close > self.donchian_exit_high


def compute_ema(values: Sequence[float], period: int) -> list[float | None]:
    if period <= 0:
        raise ValueError("EMA period must be positive")
    n = len(values)
    result: list[float | None] = [None] * n
    if n < period:
        return result

    sma = sum(values[:period]) / period
    result[period - 1] = sma
    alpha = 2.0 / (period + 1)
    prev = sma
    for i in range(period, n):
        curr = (values[i] - prev) * alpha + prev
        result[i] = curr
        prev = curr
    return result


def compute_atr(candles: Sequence[Candle], period: int) -> list[float | None]:
    """Wilder's Average True Range."""
    if period <= 0:
        raise ValueError("ATR period must be positive")
    n = len(candles)
    result: list[float | None] = [None] * n
    if n < period + 1:
        return result

    true_ranges: list[float] = [0.0] * n
    true_ranges[0] = candles[0].high - candles[0].low
    for i in range(1, n):
        prev_close = candles[i - 1].close
        tr = max(
            candles[i].high - candles[i].low,
            abs(candles[i].high - prev_close),
            abs(candles[i].low - prev_close),
        )
        true_ranges[i] = tr

    # Wilder's seed: mean of TR[1..period]
    first_atr = sum(true_ranges[1 : period + 1]) / period
    result[period] = first_atr
    prev_atr = first_atr
    for i in range(period + 1, n):
        curr_atr = (prev_atr * (period - 1) + true_ranges[i]) / period
        result[i] = curr_atr
        prev_atr = curr_atr
    return result


def compute_donchian_prior_low(candles: Sequence[Candle], period: int) -> list[float | None]:
    """Lowest low of the prior `period` closed candles [i-period, i-1] (no look-ahead)."""
    if period <= 0:
        raise ValueError("Donchian period must be positive")
    n = len(candles)
    result: list[float | None] = [None] * n
    for i in range(period, n):
        result[i] = min(c.low for c in candles[i - period : i])
    return result


def compute_donchian_prior_high(candles: Sequence[Candle], period: int) -> list[float | None]:
    """Highest high of the prior `period` closed candles [i-period, i-1] (no look-ahead)."""
    if period <= 0:
        raise ValueError("Donchian period must be positive")
    n = len(candles)
    result: list[float | None] = [None] * n
    for i in range(period, n):
        result[i] = max(c.high for c in candles[i - period : i])
    return result


def compute_indicator_series(
    candles: Sequence[Candle],
    cfg: IndicatorConfig,
) -> list[IndicatorSnapshot | None]:
    closes = [c.close for c in candles]
    ema_fast = compute_ema(closes, cfg.ema_fast_period)
    ema_slow = compute_ema(closes, cfg.ema_slow_period)
    atr = compute_atr(candles, cfg.atr_period)
    dc_low = compute_donchian_prior_low(candles, cfg.donchian_entry_period)
    dc_high = compute_donchian_prior_high(candles, cfg.donchian_exit_period)

    snapshots: list[IndicatorSnapshot | None] = []
    for i, c in enumerate(candles):
        if (
            ema_fast[i] is None
            or ema_slow[i] is None
            or atr[i] is None
            or dc_low[i] is None
            or dc_high[i] is None
        ):
            snapshots.append(None)
        else:
            snapshots.append(
                IndicatorSnapshot(
                    date=c.date,
                    open=c.open,
                    high=c.high,
                    low=c.low,
                    close=c.close,
                    ema_fast=ema_fast[i],
                    ema_slow=ema_slow[i],
                    donchian_entry_low=dc_low[i],
                    donchian_exit_high=dc_high[i],
                    atr=atr[i],
                )
            )
    return snapshots


def compute_latest_snapshot(
    candles: Sequence[Candle],
    cfg: IndicatorConfig,
) -> IndicatorSnapshot:
    series = compute_indicator_series(candles, cfg)
    if not series or series[-1] is None:
        raise ValueError(
            f"Not enough candles ({len(candles)}) to compute indicators "
            f"(need at least {max(cfg.ema_slow_period, cfg.donchian_entry_period + 1, cfg.atr_period + 1)})."
        )
    return series[-1]
