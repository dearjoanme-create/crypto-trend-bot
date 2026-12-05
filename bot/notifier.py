from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from bot.config import BotConfig
from bot.engine import DailySummary, PortfolioState

COLOR_GREEN = 0x2ECC71
COLOR_RED = 0xE74C3C
COLOR_AMBER = 0xF39C12
COLOR_BLUE = 0x3498DB


def _fmt_price(price: float) -> str:
    if price >= 1000:
        return f"{price:,.2f}"
    if price >= 10:
        return f"{price:,.3f}"
    return f"{price:,.4f}"


def _truncate(text: str, limit: int = 1024) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 4] + "\n..."


def _resolve_mention(config_mention: str, override: str | None) -> str:
    if override is not None:
        cleaned = override.strip()
        if cleaned.lower() in {"none", "off", "false"}:
            return ""
        if cleaned:
            return cleaned
    default = config_mention.strip()
    if default.lower() in {"none", "off", "false"}:
        return ""
    return default


def _build_trade_mention_content(
    summary: DailySummary,
    mention: str,
    dry_run: bool,
) -> str:
    has_cb = any(a.action == "CIRCUIT_BREAKER" for a in summary.actions)
    closes = [
        a.symbol.replace("USDT", "")
        for a in summary.actions
        if a.action == "CLOSE_SHORT"
    ]
    opens = [
        a.symbol.replace("USDT", "")
        for a in summary.actions
        if a.action == "OPEN_SHORT"
    ]
    parts: list[str] = []
    if has_cb:
        parts.append("🚨 熔斷觸發")
    if closes:
        parts.append(f"平空 {', '.join(closes)}")
    if opens:
        parts.append(f"開空 {', '.join(opens)}")

    prefix = "[DRY-RUN] " if dry_run else ""
    detail = "｜".join(parts) if parts else "交易異動"
    return f"{prefix}{mention} 📢 進出場提醒：{detail}"


def build_discord_payload(
    summary: DailySummary,
    state: PortfolioState,
    cfg: BotConfig,
    dry_run: bool = False,
    mention_override: str | None = None,
) -> dict:
    tz = ZoneInfo(cfg.timezone)
    now_local = datetime.now(tz).strftime("%Y-%m-%d %H:%M %Z")

    has_trade_action = (not summary.skipped_duplicate) and any(
        a.action in {"OPEN_SHORT", "CLOSE_SHORT", "CIRCUIT_BREAKER"}
        for a in summary.actions
    )
    if summary.circuit_breaker_active:
        color = COLOR_RED
        status_badge = "🔴 熔斷啟動（暫停開新倉）"
    elif has_trade_action:
        color = COLOR_AMBER
        status_badge = "🟡 今日有交易動作"
    else:
        color = COLOR_GREEN if summary.total_return_pct >= 0 else COLOR_BLUE
        status_badge = "🟢 正常運行"

    title_prefix = "[DRY-RUN] " if dry_run else ""
    title = f"{title_prefix}📉 {cfg.strategy_name}"
    description = (
        f"**日線結算 (UTC)**：`{summary.date}`　|　**狀態**：{status_badge}\n"
        f"**策略**：Donchian {cfg.indicators.donchian_entry_period}/{cfg.indicators.donchian_exit_period} "
        f"+ EMA {cfg.indicators.ema_fast_period}/{cfg.indicators.ema_slow_period} "
        f"+ {cfg.indicators.atr_stop_multiplier:g}×ATR 移動停損"
    )

    # Field 1: Portfolio Overview
    dd_buffer = (cfg.risk.circuit_breaker_drawdown_pct + summary.drawdown_pct) * 100
    overview_lines = [
        f"• **總權益**：`{summary.equity:,.2f} USDT`（`{summary.total_return_pct * 100:+.2f}%`）",
        f"• **現金 / 未實現**：`{summary.cash:,.2f}` / `{summary.unrealized_pnl:+,.2f} USDT`",
        f"• **歷史高點 / 回撤**：`{summary.peak_equity:,.2f}` / `{summary.drawdown_pct * 100:.2f}%`（距熔斷 `{dd_buffer:.2f}%`）",
        f"• **總槓桿**：`{summary.gross_leverage:.2f}x / {cfg.risk.max_total_leverage:.2f}x`",
        f"• **總同時風險**：`{summary.open_risk_pct * 100:.2f}% / {cfg.risk.max_total_risk_pct * 100:.1f}%`（`{summary.open_risk_usdt:,.2f} USDT`）",
    ]
    if state.closed_trades_count > 0:
        win_rate = (state.winning_trades_count / state.closed_trades_count) * 100
        overview_lines.append(
            f"• **歷史平倉**：`{state.closed_trades_count}` 筆（勝率 `{win_rate:.1f}%`，已實現 `{state.total_realized_pnl:+,.2f} USDT`）"
        )

    # Field 2: Today's Actions
    if summary.skipped_duplicate:
        action_text = "本日日線已完成結算，無重複執行。"
    elif not summary.actions:
        action_text = "今日無進出場訊號。"
    else:
        act_lines: list[str] = []
        for a in summary.actions:
            if a.action == "OPEN_SHORT":
                act_lines.append(
                    f"🔻 **開空 {a.symbol}** @ `{_fmt_price(a.price)}` | "
                    f"名目 `{a.notional:,.0f}U` | 停損 `{_fmt_price(a.stop_price)}`（{a.details}）"
                )
            elif a.action == "CLOSE_SHORT":
                emoji = "✅" if a.net_pnl >= 0 else "🛑"
                act_lines.append(
                    f"{emoji} **平空 {a.symbol}** `{a.reason}` @ `{_fmt_price(a.price)}` | "
                    f"損益 `{a.net_pnl:+,.2f}U` (`{a.r_multiple:+.2f}R`)"
                )
            elif a.action == "CIRCUIT_BREAKER":
                act_lines.append(f"🚨 **熔斷觸發**：{a.details}")
            else:
                act_lines.append(f"⚠️ **略過 {a.symbol}** `{a.reason}`：{a.details}")
        action_text = "\n".join(act_lines)

    # Field 3: Open Positions
    if not state.positions:
        pos_text = "目前空手（0 / 4 倉位）。"
    else:
        pos_lines: list[str] = []
        for sym in cfg.symbols:
            if sym not in state.positions:
                continue
            pos = state.positions[sym]
            snap = summary.snapshots[sym]
            upnl = pos.unrealized_pnl(snap.close)
            upnl_pct = ((pos.entry_price - snap.close) / pos.entry_price) * 100
            notional = pos.notional(snap.close)
            pos_lines.append(
                f"• **{sym.replace('USDT', '')}** 進 `{_fmt_price(pos.entry_price)}` → 現 `{_fmt_price(snap.close)}` | "
                f"`{upnl:+,.2f}U` (`{upnl_pct:+.2f}%`) | 倉位 `{notional:,.0f}U`\n"
                f"  ↳ 3×ATR 停損 `{_fmt_price(pos.trailing_stop)}`｜DC10 高 `{_fmt_price(snap.donchian_exit_high)}`"
            )
        pos_text = "\n".join(pos_lines)

    # Field 4: 4-Coin Market Scan
    scan_lines: list[str] = []
    for sym in cfg.symbols:
        snap = summary.snapshots[sym]
        coin = sym.replace("USDT", "")
        trend_icon = "📉" if snap.is_downtrend else "📈"
        if sym in state.positions:
            tag = "持空"
        elif snap.is_short_entry_signal:
            tag = "觸發空訊"
        else:
            tag = "觀望"
        scan_lines.append(
            f"{trend_icon} **{coin}** `{_fmt_price(snap.close)}` | "
            f"EMA20/50 `{_fmt_price(snap.ema_fast)}/{_fmt_price(snap.ema_slow)}` | "
            f"DC20低 `{_fmt_price(snap.donchian_entry_low)}` | `{tag}`"
        )

    embed = {
        "title": title,
        "description": description,
        "color": color,
        "fields": [
            {
                "name": "💼 共享資金池總覽",
                "value": _truncate("\n".join(overview_lines)),
                "inline": False,
            },
            {
                "name": "⚡ 今日交易與風控動作",
                "value": _truncate(action_text),
                "inline": False,
            },
            {
                "name": f"📌 當前持倉 ({len(state.positions)} / {len(cfg.symbols)})",
                "value": _truncate(pos_text),
                "inline": False,
            },
            {
                "name": "🔎 四幣日線掃描",
                "value": _truncate("\n".join(scan_lines)),
                "inline": False,
            },
        ],
        "footer": {
            "text": f"crypto-trend-bot • 執行時間 {now_local}",
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    payload: dict = {
        "username": "Crypto Trend Bot",
        "embeds": [embed],
        "allowed_mentions": {"parse": []},
    }
    if has_trade_action:
        mention = _resolve_mention(cfg.notifications.trade_mention, mention_override)
        if mention:
            payload["content"] = _build_trade_mention_content(summary, mention, dry_run)
            payload["allowed_mentions"] = {"parse": ["everyone", "users", "roles"]}
    return payload


def send_discord_webhook(webhook_url: str, payload: dict, timeout: int = 15) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "crypto-trend-bot/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status not in (200, 204):
                raise RuntimeError(f"Discord webhook returned HTTP {resp.status}")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Discord webhook HTTP {exc.code}: {err_body}") from exc
