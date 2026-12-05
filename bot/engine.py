from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from bot.config import BotConfig
from bot.indicators import IndicatorSnapshot


@dataclass
class ShortPosition:
    symbol: str
    entry_date: str
    entry_price: float
    qty: float
    entry_fee: float
    initial_stop: float
    trailing_stop: float
    lowest_low_since_entry: float
    entry_atr: float
    initial_risk_usdt: float

    def unrealized_pnl(self, mark_price: float) -> float:
        return (self.entry_price - mark_price) * self.qty

    def notional(self, mark_price: float) -> float:
        return mark_price * self.qty

    def open_stop_risk(self, mark_price: float) -> float:
        """Current mark-to-market loss if trailing_stop is hit from mark_price."""
        return max(0.0, (self.trailing_stop - mark_price) * self.qty)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ShortPosition":
        return cls(
            symbol=str(data["symbol"]),
            entry_date=str(data["entry_date"]),
            entry_price=float(data["entry_price"]),
            qty=float(data["qty"]),
            entry_fee=float(data["entry_fee"]),
            initial_stop=float(data["initial_stop"]),
            trailing_stop=float(data["trailing_stop"]),
            lowest_low_since_entry=float(data["lowest_low_since_entry"]),
            entry_atr=float(data["entry_atr"]),
            initial_risk_usdt=float(data["initial_risk_usdt"]),
        )


@dataclass
class TradeRecord:
    symbol: str
    side: str
    entry_date: str
    exit_date: str
    entry_price: float
    exit_price: float
    qty: float
    notional_entry: float
    fees_total: float
    gross_pnl: float
    net_pnl: float
    return_on_notional_pct: float
    r_multiple: float
    exit_reason: str


@dataclass
class ActionEvent:
    date: str
    symbol: str
    action: str  # OPEN_SHORT, CLOSE_SHORT, SKIP_ENTRY, CIRCUIT_BREAKER
    reason: str
    price: float
    qty: float = 0.0
    notional: float = 0.0
    stop_price: float = 0.0
    net_pnl: float = 0.0
    r_multiple: float = 0.0
    details: str = ""


@dataclass
class PortfolioState:
    initial_capital: float
    cash: float
    peak_equity: float
    last_processed_date: str | None = None
    circuit_breaker_active: bool = False
    circuit_breaker_triggered_date: str | None = None
    circuit_breaker_drawdown_pct: float | None = None
    positions: dict[str, ShortPosition] = field(default_factory=dict)
    total_realized_pnl: float = 0.0
    total_fees_paid: float = 0.0
    closed_trades_count: int = 0
    winning_trades_count: int = 0

    @classmethod
    def initial(cls, initial_capital: float) -> "PortfolioState":
        return cls(
            initial_capital=initial_capital,
            cash=initial_capital,
            peak_equity=initial_capital,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "initial_capital": round(self.initial_capital, 6),
            "cash": round(self.cash, 6),
            "peak_equity": round(self.peak_equity, 6),
            "last_processed_date": self.last_processed_date,
            "circuit_breaker_active": self.circuit_breaker_active,
            "circuit_breaker_triggered_date": self.circuit_breaker_triggered_date,
            "circuit_breaker_drawdown_pct": self.circuit_breaker_drawdown_pct,
            "positions": {k: v.to_dict() for k, v in self.positions.items()},
            "total_realized_pnl": round(self.total_realized_pnl, 6),
            "total_fees_paid": round(self.total_fees_paid, 6),
            "closed_trades_count": self.closed_trades_count,
            "winning_trades_count": self.winning_trades_count,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PortfolioState":
        positions = {
            k: ShortPosition.from_dict(v)
            for k, v in data.get("positions", {}).items()
        }
        return cls(
            initial_capital=float(data["initial_capital"]),
            cash=float(data["cash"]),
            peak_equity=float(data["peak_equity"]),
            last_processed_date=data.get("last_processed_date"),
            circuit_breaker_active=bool(data.get("circuit_breaker_active", False)),
            circuit_breaker_triggered_date=data.get("circuit_breaker_triggered_date"),
            circuit_breaker_drawdown_pct=data.get("circuit_breaker_drawdown_pct"),
            positions=positions,
            total_realized_pnl=float(data.get("total_realized_pnl", 0.0)),
            total_fees_paid=float(data.get("total_fees_paid", 0.0)),
            closed_trades_count=int(data.get("closed_trades_count", 0)),
            winning_trades_count=int(data.get("winning_trades_count", 0)),
        )


@dataclass
class DailySummary:
    date: str
    skipped_duplicate: bool
    cash: float
    unrealized_pnl: float
    equity: float
    peak_equity: float
    drawdown_pct: float
    total_return_pct: float
    open_positions_count: int
    gross_notional: float
    gross_leverage: float
    open_risk_usdt: float
    open_risk_pct: float
    circuit_breaker_active: bool
    actions: list[ActionEvent]
    closed_trades: list[TradeRecord]
    snapshots: dict[str, IndicatorSnapshot]


def compute_portfolio_metrics(
    state: PortfolioState,
    mark_prices: dict[str, float],
) -> dict[str, float]:
    unrealized_pnl = 0.0
    gross_notional = 0.0
    open_risk_usdt = 0.0
    for sym, pos in state.positions.items():
        price = mark_prices[sym]
        unrealized_pnl += pos.unrealized_pnl(price)
        gross_notional += pos.notional(price)
        open_risk_usdt += pos.open_stop_risk(price)

    equity = state.cash + unrealized_pnl
    gross_leverage = (gross_notional / equity) if equity > 0 else 0.0
    open_risk_pct = (open_risk_usdt / equity) if equity > 0 else 0.0
    peak = max(state.peak_equity, equity)
    drawdown_pct = ((equity - peak) / peak) if peak > 0 else 0.0
    total_return_pct = (
        ((equity - state.initial_capital) / state.initial_capital)
        if state.initial_capital > 0
        else 0.0
    )
    return {
        "unrealized_pnl": unrealized_pnl,
        "equity": equity,
        "peak_equity": peak,
        "drawdown_pct": drawdown_pct,
        "total_return_pct": total_return_pct,
        "gross_notional": gross_notional,
        "gross_leverage": gross_leverage,
        "open_risk_usdt": open_risk_usdt,
        "open_risk_pct": open_risk_pct,
    }


def _close_short_position(
    state: PortfolioState,
    pos: ShortPosition,
    raw_exit_price: float,
    exit_date: str,
    reason: str,
    cfg: BotConfig,
) -> tuple[TradeRecord, ActionEvent]:
    # Covering a short buys back at slightly higher price due to slippage.
    exec_exit_price = raw_exit_price * (1.0 + cfg.execution.slippage_rate)
    exit_notional = exec_exit_price * pos.qty
    exit_fee = exit_notional * cfg.execution.fee_rate

    gross_pnl = (pos.entry_price - exec_exit_price) * pos.qty
    # Entry fee was already deducted from cash at entry; deduct exit_fee now.
    state.cash += gross_pnl - exit_fee
    net_pnl = gross_pnl - pos.entry_fee - exit_fee
    fees_total = pos.entry_fee + exit_fee

    state.total_realized_pnl += net_pnl
    state.total_fees_paid += exit_fee
    state.closed_trades_count += 1
    if net_pnl > 0:
        state.winning_trades_count += 1

    notional_entry = pos.entry_price * pos.qty
    ret_pct = (net_pnl / notional_entry) if notional_entry > 0 else 0.0
    r_mult = (net_pnl / pos.initial_risk_usdt) if pos.initial_risk_usdt > 0 else 0.0

    del state.positions[pos.symbol]

    trade = TradeRecord(
        symbol=pos.symbol,
        side="SHORT",
        entry_date=pos.entry_date,
        exit_date=exit_date,
        entry_price=pos.entry_price,
        exit_price=exec_exit_price,
        qty=pos.qty,
        notional_entry=notional_entry,
        fees_total=fees_total,
        gross_pnl=gross_pnl,
        net_pnl=net_pnl,
        return_on_notional_pct=ret_pct,
        r_multiple=r_mult,
        exit_reason=reason,
    )
    event = ActionEvent(
        date=exit_date,
        symbol=pos.symbol,
        action="CLOSE_SHORT",
        reason=reason,
        price=exec_exit_price,
        qty=pos.qty,
        notional=exit_notional,
        stop_price=pos.trailing_stop,
        net_pnl=net_pnl,
        r_multiple=r_mult,
    )
    return trade, event


def process_daily_bar(
    state: PortfolioState,
    snapshots: dict[str, IndicatorSnapshot],
    cfg: BotConfig,
    force: bool = False,
) -> DailySummary:
    """Process one closed daily bar across the shared-capital universe."""
    missing = [s for s in cfg.symbols if s not in snapshots]
    if missing:
        raise ValueError(f"Missing indicator snapshots for symbols: {missing}")

    dates = {snapshots[s].date for s in cfg.symbols}
    if len(dates) != 1:
        raise ValueError(f"Misaligned daily candle dates across universe: {dates}")
    bar_date = next(iter(dates))
    mark_prices = {s: snapshots[s].close for s in cfg.symbols}

    if not force and state.last_processed_date == bar_date:
        metrics = compute_portfolio_metrics(state, mark_prices)
        return DailySummary(
            date=bar_date,
            skipped_duplicate=True,
            cash=state.cash,
            unrealized_pnl=metrics["unrealized_pnl"],
            equity=metrics["equity"],
            peak_equity=state.peak_equity,
            drawdown_pct=metrics["drawdown_pct"],
            total_return_pct=metrics["total_return_pct"],
            open_positions_count=len(state.positions),
            gross_notional=metrics["gross_notional"],
            gross_leverage=metrics["gross_leverage"],
            open_risk_usdt=metrics["open_risk_usdt"],
            open_risk_pct=metrics["open_risk_pct"],
            circuit_breaker_active=state.circuit_breaker_active,
            actions=[],
            closed_trades=[],
            snapshots=snapshots,
        )

    actions: list[ActionEvent] = []
    closed_trades: list[TradeRecord] = []
    exited_today: set[str] = set()

    # 1. Check exits on existing short positions BEFORE updating trailing stop or opening new trades.
    for sym in list(cfg.symbols):
        if sym not in state.positions:
            continue
        pos = state.positions[sym]
        snap = snapshots[sym]

        # 1a. Check resting 3xATR trailing stop (intraday high >= resting trailing_stop).
        if snap.high >= pos.trailing_stop:
            # Protect against overnight gap above stop.
            trigger_price = max(snap.open, pos.trailing_stop)
            trade, event = _close_short_position(
                state, pos, trigger_price, bar_date, "ATR_TRAILING_STOP", cfg
            )
            closed_trades.append(trade)
            actions.append(event)
            exited_today.add(sym)
            continue

        # 1b. Check Donchian 10-day high close breakout exit.
        if snap.is_donchian_exit_signal:
            trade, event = _close_short_position(
                state, pos, snap.close, bar_date, "DONCHIAN_10_EXIT", cfg
            )
            closed_trades.append(trade)
            actions.append(event)
            exited_today.add(sym)
            continue

        # 1c. Still open: ratchet 3xATR trailing stop downward only (never loosen).
        pos.lowest_low_since_entry = min(pos.lowest_low_since_entry, snap.low)
        candidate_stop = (
            pos.lowest_low_since_entry + cfg.indicators.atr_stop_multiplier * snap.atr
        )
        pos.trailing_stop = min(pos.trailing_stop, candidate_stop)

    # 2. Mark-to-market equity & check -15% drawdown circuit breaker.
    pre_entry_metrics = compute_portfolio_metrics(state, mark_prices)
    equity = pre_entry_metrics["equity"]
    if equity > state.peak_equity:
        state.peak_equity = equity

    drawdown_pct = (
        (equity - state.peak_equity) / state.peak_equity
        if state.peak_equity > 0
        else 0.0
    )

    if (
        not state.circuit_breaker_active
        and drawdown_pct <= -cfg.risk.circuit_breaker_drawdown_pct
    ):
        state.circuit_breaker_active = True
        state.circuit_breaker_triggered_date = bar_date
        state.circuit_breaker_drawdown_pct = round(drawdown_pct, 6)
        actions.append(
            ActionEvent(
                date=bar_date,
                symbol="PORTFOLIO",
                action="CIRCUIT_BREAKER",
                reason="MAX_DRAWDOWN_BREACHED",
                price=0.0,
                details=(
                    f"權益回撤達 {drawdown_pct * 100:.2f}%（門檻 "
                    f"-{cfg.risk.circuit_breaker_drawdown_pct * 100:.1f}%），強制平倉並暫停開新倉"
                ),
            )
        )
        # Flatten all remaining open positions immediately.
        for sym in list(cfg.symbols):
            if sym in state.positions:
                pos = state.positions[sym]
                snap = snapshots[sym]
                trade, event = _close_short_position(
                    state, pos, snap.close, bar_date, "CIRCUIT_BREAKER_FLATTEN", cfg
                )
                closed_trades.append(trade)
                actions.append(event)
                exited_today.add(sym)

    # 3. Evaluate new short entries in deterministic symbol priority order.
    for sym in cfg.symbols:
        if sym in state.positions or sym in exited_today:
            continue
        snap = snapshots[sym]
        if not snap.is_short_entry_signal:
            continue

        if state.circuit_breaker_active:
            actions.append(
                ActionEvent(
                    date=bar_date,
                    symbol=sym,
                    action="SKIP_ENTRY",
                    reason="CIRCUIT_BREAKER_ACTIVE",
                    price=snap.close,
                    details="熔斷機制啟動中，停止開新倉",
                )
            )
            continue

        curr_metrics = compute_portfolio_metrics(state, mark_prices)
        curr_equity = curr_metrics["equity"]
        if curr_equity <= 0:
            actions.append(
                ActionEvent(
                    date=bar_date,
                    symbol=sym,
                    action="SKIP_ENTRY",
                    reason="ZERO_EQUITY",
                    price=snap.close,
                )
            )
            continue

        # Short fill price with adverse slippage (selling slightly lower than close).
        exec_entry_price = snap.close * (1.0 - cfg.execution.slippage_rate)
        stop_distance = cfg.indicators.atr_stop_multiplier * snap.atr
        if stop_distance <= 0 or exec_entry_price <= 0:
            actions.append(
                ActionEvent(
                    date=bar_date,
                    symbol=sym,
                    action="SKIP_ENTRY",
                    reason="INVALID_ATR",
                    price=snap.close,
                )
            )
            continue

        initial_stop = exec_entry_price + stop_distance

        # Risk constraint: per-coin 1.5%, total concurrent risk <= 6%.
        max_total_risk_usdt = curr_equity * cfg.risk.max_total_risk_pct
        rem_risk_usdt = max(0.0, max_total_risk_usdt - curr_metrics["open_risk_usdt"])
        per_coin_risk_usdt = curr_equity * cfg.risk.risk_per_trade_pct
        allowed_risk_usdt = min(per_coin_risk_usdt, rem_risk_usdt)

        if allowed_risk_usdt <= 0:
            actions.append(
                ActionEvent(
                    date=bar_date,
                    symbol=sym,
                    action="SKIP_ENTRY",
                    reason="MAX_TOTAL_RISK_REACHED",
                    price=snap.close,
                    details=(
                        f"總同時風險已達上限 "
                        f"{curr_metrics['open_risk_pct'] * 100:.2f}% / "
                        f"{cfg.risk.max_total_risk_pct * 100:.1f}%"
                    ),
                )
            )
            continue

        qty_by_risk = allowed_risk_usdt / stop_distance
        notional_by_risk = qty_by_risk * exec_entry_price

        # Leverage constraint: total gross notional <= 1.0x equity.
        max_total_notional = curr_equity * cfg.risk.max_total_leverage
        rem_notional = max(0.0, max_total_notional - curr_metrics["gross_notional"])
        if rem_notional < cfg.risk.min_notional_usdt:
            actions.append(
                ActionEvent(
                    date=bar_date,
                    symbol=sym,
                    action="SKIP_ENTRY",
                    reason="MAX_LEVERAGE_REACHED",
                    price=snap.close,
                    details=(
                        f"總槓桿已達上限 "
                        f"{curr_metrics['gross_leverage']:.2f}x / "
                        f"{cfg.risk.max_total_leverage:.2f}x"
                    ),
                )
            )
            continue

        capped_by_leverage = notional_by_risk > rem_notional
        final_notional = min(notional_by_risk, rem_notional)
        if final_notional < cfg.risk.min_notional_usdt:
            actions.append(
                ActionEvent(
                    date=bar_date,
                    symbol=sym,
                    action="SKIP_ENTRY",
                    reason="BELOW_MIN_NOTIONAL",
                    price=snap.close,
                    details=f"可開倉名目價值 {final_notional:.2f} USDT 低於門檻",
                )
            )
            continue

        final_qty = final_notional / exec_entry_price
        entry_fee = final_notional * cfg.execution.fee_rate
        actual_initial_risk = final_qty * stop_distance

        state.cash -= entry_fee
        state.total_fees_paid += entry_fee
        state.positions[sym] = ShortPosition(
            symbol=sym,
            entry_date=bar_date,
            entry_price=exec_entry_price,
            qty=final_qty,
            entry_fee=entry_fee,
            initial_stop=initial_stop,
            trailing_stop=initial_stop,
            lowest_low_since_entry=min(exec_entry_price, snap.low),
            entry_atr=snap.atr,
            initial_risk_usdt=actual_initial_risk,
        )

        details = f"風險 {actual_initial_risk / curr_equity * 100:.2f}%"
        if capped_by_leverage:
            details += "（已依 1x 總槓桿上限縮減部位）"
        actions.append(
            ActionEvent(
                date=bar_date,
                symbol=sym,
                action="OPEN_SHORT",
                reason="DONCHIAN_20_EMA_SHORT",
                price=exec_entry_price,
                qty=final_qty,
                notional=final_notional,
                stop_price=initial_stop,
                details=details,
            )
        )

    state.last_processed_date = bar_date

    # 4. Final end-of-day mark-to-market snapshot.
    final_metrics = compute_portfolio_metrics(state, mark_prices)
    if final_metrics["equity"] > state.peak_equity:
        state.peak_equity = final_metrics["equity"]
        final_metrics["drawdown_pct"] = 0.0
    else:
        final_metrics["drawdown_pct"] = (
            (final_metrics["equity"] - state.peak_equity) / state.peak_equity
            if state.peak_equity > 0
            else 0.0
        )

    return DailySummary(
        date=bar_date,
        skipped_duplicate=False,
        cash=state.cash,
        unrealized_pnl=final_metrics["unrealized_pnl"],
        equity=final_metrics["equity"],
        peak_equity=state.peak_equity,
        drawdown_pct=final_metrics["drawdown_pct"],
        total_return_pct=final_metrics["total_return_pct"],
        open_positions_count=len(state.positions),
        gross_notional=final_metrics["gross_notional"],
        gross_leverage=final_metrics["gross_leverage"],
        open_risk_usdt=final_metrics["open_risk_usdt"],
        open_risk_pct=final_metrics["open_risk_pct"],
        circuit_breaker_active=state.circuit_breaker_active,
        actions=actions,
        closed_trades=closed_trades,
        snapshots=snapshots,
    )


def reset_circuit_breaker(state: PortfolioState, mark_prices: dict[str, float]) -> None:
    """Manually reset circuit breaker and re-anchor peak equity to current equity."""
    metrics = compute_portfolio_metrics(state, mark_prices)
    state.circuit_breaker_active = False
    state.circuit_breaker_triggered_date = None
    state.circuit_breaker_drawdown_pct = None
    state.peak_equity = max(metrics["equity"], 1e-6)
