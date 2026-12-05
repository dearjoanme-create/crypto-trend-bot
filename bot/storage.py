from __future__ import annotations

import csv
import json
from pathlib import Path

from bot.config import BotConfig
from bot.engine import DailySummary, PortfolioState, TradeRecord

TRADES_HEADER = [
    "symbol",
    "side",
    "entry_date",
    "exit_date",
    "entry_price",
    "exit_price",
    "qty",
    "notional_entry",
    "fees_total",
    "gross_pnl",
    "net_pnl",
    "return_on_notional_pct",
    "r_multiple",
    "exit_reason",
]

EQUITY_HEADER = [
    "date",
    "cash",
    "unrealized_pnl",
    "equity",
    "peak_equity",
    "drawdown_pct",
    "total_return_pct",
    "open_positions",
    "gross_notional",
    "gross_leverage",
    "open_risk_usdt",
    "open_risk_pct",
    "circuit_breaker_active",
]


class StateStore:
    def __init__(self, state_dir: str | Path) -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.state_dir / "portfolio_state.json"
        self.trades_file = self.state_dir / "trades.csv"
        self.equity_file = self.state_dir / "equity_curve.csv"
        self.report_file = self.state_dir / "latest_report.md"

    def load_state(self, initial_capital: float) -> PortfolioState:
        if not self.state_file.exists():
            return PortfolioState.initial(initial_capital)
        data = json.loads(self.state_file.read_text(encoding="utf-8"))
        return PortfolioState.from_dict(data)

    def save_state(self, state: PortfolioState) -> None:
        self.state_file.write_text(
            json.dumps(state.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def append_trades(self, trades: list[TradeRecord]) -> None:
        if not trades:
            return
        file_exists = self.trades_file.exists() and self.trades_file.stat().st_size > 0
        with self.trades_file.open("a", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            if not file_exists:
                writer.writerow(TRADES_HEADER)
            for t in trades:
                writer.writerow(
                    [
                        t.symbol,
                        t.side,
                        t.entry_date,
                        t.exit_date,
                        f"{t.entry_price:.6f}",
                        f"{t.exit_price:.6f}",
                        f"{t.qty:.8f}",
                        f"{t.notional_entry:.4f}",
                        f"{t.fees_total:.4f}",
                        f"{t.gross_pnl:.4f}",
                        f"{t.net_pnl:.4f}",
                        f"{t.return_on_notional_pct * 100:.4f}",
                        f"{t.r_multiple:.4f}",
                        t.exit_reason,
                    ]
                )

    def upsert_equity_row(self, summary: DailySummary) -> None:
        rows: list[list[str]] = []
        if self.equity_file.exists() and self.equity_file.stat().st_size > 0:
            with self.equity_file.open("r", encoding="utf-8", newline="") as f:
                reader = list(csv.reader(f))
                if reader and reader[0] == EQUITY_HEADER:
                    rows = [r for r in reader[1:] if r and r[0] != summary.date]

        rows.append(
            [
                summary.date,
                f"{summary.cash:.4f}",
                f"{summary.unrealized_pnl:.4f}",
                f"{summary.equity:.4f}",
                f"{summary.peak_equity:.4f}",
                f"{summary.drawdown_pct * 100:.4f}",
                f"{summary.total_return_pct * 100:.4f}",
                str(summary.open_positions_count),
                f"{summary.gross_notional:.4f}",
                f"{summary.gross_leverage:.4f}",
                f"{summary.open_risk_usdt:.4f}",
                f"{summary.open_risk_pct * 100:.4f}",
                "true" if summary.circuit_breaker_active else "false",
            ]
        )
        rows.sort(key=lambda r: r[0])

        with self.equity_file.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(EQUITY_HEADER)
            writer.writerows(rows)

    def write_markdown_report(
        self,
        summary: DailySummary,
        state: PortfolioState,
        cfg: BotConfig,
        data_sources: dict[str, str],
    ) -> str:
        lines: list[str] = [
            f"# {cfg.strategy_name}",
            "",
            f"- **日線結算日 (UTC)**：`{summary.date}`",
            f"- **系統狀態**：{'🔴 熔斷啟動（暫停開新倉）' if summary.circuit_breaker_active else '🟢 正常運行'}",
            f"- **資料來源**：{', '.join(f'{k}={v}' for k, v in data_sources.items())}",
            "",
            "## 資金池總覽",
            "",
            "| 指標 | 數值 | 風控上限 |",
            "| --- | ---: | ---: |",
            f"| 總權益 (Equity) | {summary.equity:,.2f} USDT | 初始 {state.initial_capital:,.2f} USDT |",
            f"| 累計報酬 | {summary.total_return_pct * 100:+.2f}% | — |",
            f"| 已實現現金 (Cash) | {summary.cash:,.2f} USDT | — |",
            f"| 未實現損益 | {summary.unrealized_pnl:+,.2f} USDT | — |",
            f"| 歷史最高權益 | {summary.peak_equity:,.2f} USDT | — |",
            f"| 當前回撤 | {summary.drawdown_pct * 100:.2f}% | 熔斷 -{cfg.risk.circuit_breaker_drawdown_pct * 100:.1f}% |",
            f"| 總槓桿 | {summary.gross_leverage:.2f}x | ≤ {cfg.risk.max_total_leverage:.2f}x |",
            f"| 總同時風險 | {summary.open_risk_pct * 100:.2f}% ({summary.open_risk_usdt:,.2f} USDT) | ≤ {cfg.risk.max_total_risk_pct * 100:.1f}% |",
            "",
            "## 今日動作",
            "",
        ]

        if summary.skipped_duplicate:
            lines.append("- 本日日線已處理過，無重複下單。")
        elif not summary.actions:
            lines.append("- 無新進出場動作。")
        else:
            for act in summary.actions:
                if act.action == "OPEN_SHORT":
                    lines.append(
                        f"- **開空 {act.symbol}** @ `{act.price:,.4f}` | 數量 `{act.qty:.6f}` | "
                        f"名目 `{act.notional:,.2f} USDT` | 初始停損 `{act.stop_price:,.4f}` | {act.details}"
                    )
                elif act.action == "CLOSE_SHORT":
                    lines.append(
                        f"- **平空 {act.symbol}** ({act.reason}) @ `{act.price:,.4f}` | "
                        f"淨損益 `{act.net_pnl:+,.2f} USDT` (`{act.r_multiple:+.2f}R`)"
                    )
                elif act.action == "CIRCUIT_BREAKER":
                    lines.append(f"- **🚨 熔斷觸發**：{act.details}")
                else:
                    lines.append(
                        f"- **略過 {act.symbol}** ({act.reason})：{act.details or '符合跳過條件'}"
                    )

        lines.extend(["", "## 當前空單持倉", ""])
        if not state.positions:
            lines.append("- 目前空手（0 倉位）。")
        else:
            lines.extend(
                [
                    "| 幣種 | 進場日 | 進場價 | 現價 | 未實現損益 | 3×ATR 移動停損 | Donchian 10高 |",
                    "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
                ]
            )
            for sym in cfg.symbols:
                if sym not in state.positions:
                    continue
                pos = state.positions[sym]
                snap = summary.snapshots[sym]
                upnl = pos.unrealized_pnl(snap.close)
                upnl_pct = ((pos.entry_price - snap.close) / pos.entry_price) * 100
                lines.append(
                    f"| {sym} | {pos.entry_date} | {pos.entry_price:,.4f} | {snap.close:,.4f} | "
                    f"{upnl:+,.2f} ({upnl_pct:+.2f}%) | {pos.trailing_stop:,.4f} | {snap.donchian_exit_high:,.4f} |"
                )

        lines.extend(
            [
                "",
                "## 四幣日線掃描",
                "",
                "| 幣種 | 收盤價 | EMA20 / EMA50 | 趨勢 | DC20 低點 | DC10 高點 | ATR14 | 狀態 |",
                "| --- | ---: | ---: | --- | ---: | ---: | ---: | --- |",
            ]
        )
        for sym in cfg.symbols:
            snap = summary.snapshots[sym]
            trend = "空頭" if snap.is_downtrend else "多頭/盤整"
            if sym in state.positions:
                status = "持有空單"
            elif snap.is_short_entry_signal:
                status = "做空訊號"
            else:
                status = "觀望"
            lines.append(
                f"| {sym} | {snap.close:,.4f} | {snap.ema_fast:,.4f} / {snap.ema_slow:,.4f} | "
                f"{trend} | {snap.donchian_entry_low:,.4f} | {snap.donchian_exit_high:,.4f} | "
                f"{snap.atr:,.4f} | {status} |"
            )

        content = "\n".join(lines) + "\n"
        self.report_file.write_text(content, encoding="utf-8")
        return content
