from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class IndicatorConfig:
    donchian_entry_period: int = 20
    donchian_exit_period: int = 10
    ema_fast_period: int = 20
    ema_slow_period: int = 50
    atr_period: int = 14
    atr_stop_multiplier: float = 3.0


@dataclass(frozen=True)
class RiskConfig:
    risk_per_trade_pct: float = 0.015
    max_total_risk_pct: float = 0.06
    max_total_leverage: float = 1.0
    circuit_breaker_drawdown_pct: float = 0.15
    min_notional_usdt: float = 10.0


@dataclass(frozen=True)
class ExecutionConfig:
    fee_rate: float = 0.0005
    slippage_rate: float = 0.0005


@dataclass(frozen=True)
class NotificationConfig:
    trade_mention: str = "@everyone"


@dataclass(frozen=True)
class BotConfig:
    strategy_name: str
    symbols: tuple[str, ...]
    timeframe: str
    lookback_candles: int
    initial_capital_usdt: float
    indicators: IndicatorConfig
    risk: RiskConfig
    execution: ExecutionConfig
    timezone: str = "Asia/Taipei"
    notifications: NotificationConfig = NotificationConfig()

    @classmethod
    def from_file(cls, path: str | Path) -> "BotConfig":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        ind = raw.get("indicators", {})
        risk = raw.get("risk", {})
        exe = raw.get("execution", {})
        notif = raw.get("notifications", {})
        return cls(
            strategy_name=raw.get(
                "strategy_name",
                "BTC+ETH+SOL+XRP 日線順勢做空模擬盤（穩健版）",
            ),
            symbols=tuple(raw["symbols"]),
            timeframe=raw.get("timeframe", "1d"),
            lookback_candles=int(raw.get("lookback_candles", 200)),
            initial_capital_usdt=float(raw.get("initial_capital_usdt", 10000.0)),
            indicators=IndicatorConfig(
                donchian_entry_period=int(ind.get("donchian_entry_period", 20)),
                donchian_exit_period=int(ind.get("donchian_exit_period", 10)),
                ema_fast_period=int(ind.get("ema_fast_period", 20)),
                ema_slow_period=int(ind.get("ema_slow_period", 50)),
                atr_period=int(ind.get("atr_period", 14)),
                atr_stop_multiplier=float(ind.get("atr_stop_multiplier", 3.0)),
            ),
            risk=RiskConfig(
                risk_per_trade_pct=float(risk.get("risk_per_trade_pct", 0.015)),
                max_total_risk_pct=float(risk.get("max_total_risk_pct", 0.06)),
                max_total_leverage=float(risk.get("max_total_leverage", 1.0)),
                circuit_breaker_drawdown_pct=float(
                    risk.get("circuit_breaker_drawdown_pct", 0.15)
                ),
                min_notional_usdt=float(risk.get("min_notional_usdt", 10.0)),
            ),
            execution=ExecutionConfig(
                fee_rate=float(exe.get("fee_rate", 0.0005)),
                slippage_rate=float(exe.get("slippage_rate", 0.0005)),
            ),
            timezone=raw.get("timezone", "Asia/Taipei"),
            notifications=NotificationConfig(
                trade_mention=str(notif.get("trade_mention", "@everyone")).strip(),
            ),
        )
