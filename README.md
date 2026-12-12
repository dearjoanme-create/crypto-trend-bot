# crypto-trend-bot

**BTC + ETH + SOL + XRP 四幣共享資金池・日線順勢做空模擬盤（穩健版）**

每日於台灣時間 `08:17`（UTC `00:17`，避開 `00:00`/`00:05` 整點尖峰）透過 GitHub Actions 自動抓取已收盤日線資料、更新共享資金池模擬盤狀態與交易紀錄（若某日排程失敗，下次執行會自動補結算缺漏日線），並推播報告至 Discord。

---

## 策略與風控規格

| 項目 | 設定值 | 說明 |
| --- | --- | --- |
| 標的池 | `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `XRPUSDT` | 四幣共享同一資金池 |
| 週期與方向 | 日線 (`1d`, UTC 00:00 收盤)・**僅做空 (Short-only)** | 嚴格僅使用已收盤 K 棒，避免未來函數 |
| 趨勢濾網 | `EMA 20 < EMA 50` | 確認日線空頭排列 |
| 進場條件 | `EMA 20 < EMA 50` 且 `Close < Donchian 20 日低點` | 前 20 根已收盤低點（shift 1） |
| 出場條件 | `High >= 3×ATR 移動停損` **或** `Close > Donchian 10 日高點` | 移動停損採 `lowest_low_since_entry + 3×ATR(14)`，只降不升；若跳空開高則以 `max(Open, Stop)` 模擬成交 |
| 單幣風險 | **1.5% / 筆** | 依 `3×ATR` 停損距離動態計算部位數量 |
| 總同時風險 | **≤ 6.0%** | 即時檢核四幣當前持倉到移動停損之合計風險 |
| 總槓桿上限 | **≤ 1.0x** | 四幣總名目部位不超過當前權益 1 倍（超出則等比縮減新倉） |
| 熔斷機制 | **-15.0% 回撤** | 權益相對歷史最高點回撤達 `-15%` 時強制全平並暫停開新倉，需手動解除 |
| 交易成本模擬 | 手續費 `0.05%` + 滑價 `0.05%` / 單邊 | 可於 `config.json` 調整 |
| 初始模擬資金 | `10,000 USDT` | 可於 `config.json` 調整 |

> **資料來源**：優先使用無美國區地理封鎖的 Binance 公開行情節點 (`data-api.binance.vision`)，並內建 `api.binance.com` 與 `Kraken` 備援。

---

## GitHub Actions 設定

1. 前往 Repo 的 **Settings → Secrets and variables → Actions → New repository secret**：
   - Name: `DISCORD_WEBHOOK_URL`
   - Secret: 貼上你的 Discord 頻道 Webhook URL
   - （選填）如需自訂進出場 `@` 標記對象，可在 **Variables** 新增 `DISCORD_MENTION`（例如 `@here`、`<@你的Discord使用者ID>`，或 `none` 關閉）；未設定時預設於開空／平空／熔斷時標記 `@everyone`，無交易日常報告不標記。
2. 排程於 [`.github/workflows/daily-bot.yml`](.github/workflows/daily-bot.yml) 設定為：
   - `cron: '17 0 * * *'`（每天 **台灣時間 08:17** / UTC 00:17，避開 `00:00`/`00:05` 整點排隊尖峰）
3. 也可在 GitHub Actions 頁面手動點選 **Run workflow**：
   - `dry_run = true`：僅試跑並推播（不寫入 `state/` commit）
   - `reset_circuit_breaker = true`：手動解除熔斷並以當前權益重設最高權益基準

---

## 本地執行與測試

```bash
# 1. 試跑今日模擬盤（不寫入檔案、不發送 Discord）
python3 -m bot.main --dry-run --no-notify

# 2. 實際執行並寫入 state/（若有設定 DISCORD_WEBHOOK_URL 會同步推播）
python3 -m bot.main

# 3. 歷史回測（預設近 365 天）
python3 -m bot.backtest --days 365

# 4. 執行單元測試
pytest -v
```

---

## 輸出與狀態檔案

每次每日排程執行後，會自動更新並提交至 `state/`：

- `state/portfolio_state.json`：共享資金池現金、峰值權益、持倉明細、移動停損價與熔斷狀態
- `state/trades.csv`：歷史已平倉交易明細（含手續費、淨損益、R 倍數、出場原因）
- `state/equity_curve.csv`：每日權益曲線、回撤、總槓桿與總風險紀錄
- `state/latest_report.md`：最新一日 Markdown 摘要報告
