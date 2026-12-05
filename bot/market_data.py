from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from bot.indicators import Candle

BINANCE_ENDPOINTS = (
    "https://data-api.binance.vision/api/v3/klines",
    "https://api.binance.com/api/v3/klines",
)

KRAKEN_PAIR_MAP = {
    "BTCUSDT": "XBTUSD",
    "ETHUSDT": "ETHUSD",
    "SOLUSDT": "SOLUSD",
    "XRPUSDT": "XRPUSD",
}

DEFAULT_HEADERS = {
    "User-Agent": "crypto-trend-bot/1.0",
    "Accept": "application/json",
}


def _http_get_json(url: str, timeout: int = 15, retries: int = 3) -> object:
    last_exc: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=DEFAULT_HEADERS)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
            last_exc = exc
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed GET {url}: {last_exc}") from last_exc


def _fetch_binance_klines(
    endpoint: str,
    symbol: str,
    interval: str,
    limit: int,
    now_ms: int,
) -> list[Candle]:
    # Request +2 extra candles so dropping the in-progress candle still leaves `limit` closed bars.
    req_limit = min(limit + 2, 1000)
    params = urllib.parse.urlencode(
        {"symbol": symbol, "interval": interval, "limit": req_limit}
    )
    raw = _http_get_json(f"{endpoint}?{params}")
    if not isinstance(raw, list):
        raise ValueError(f"Unexpected Binance response format for {symbol}")

    candles: list[Candle] = []
    for row in raw:
        open_ms = int(row[0])
        close_ms = int(row[6])
        # Keep strictly closed candles only.
        if close_ms >= now_ms:
            continue
        dt = datetime.fromtimestamp(open_ms / 1000.0, tz=timezone.utc)
        candles.append(
            Candle(
                date=dt.strftime("%Y-%m-%d"),
                open_time_ms=open_ms,
                close_time_ms=close_ms,
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
            )
        )
    candles.sort(key=lambda c: c.open_time_ms)
    return candles[-limit:]


def _fetch_kraken_daily(symbol: str, limit: int, now_ms: int) -> list[Candle]:
    pair = KRAKEN_PAIR_MAP.get(symbol)
    if not pair:
        raise ValueError(f"No Kraken fallback mapping for {symbol}")
    since_sec = int(now_ms / 1000) - (limit + 10) * 86400
    params = urllib.parse.urlencode({"pair": pair, "interval": 1440, "since": since_sec})
    raw = _http_get_json(f"https://api.kraken.com/0/public/OHLC?{params}")
    if not isinstance(raw, dict) or raw.get("error"):
        raise ValueError(f"Kraken API error for {symbol}: {raw}")
    result = raw.get("result", {})
    rows = next((v for k, v in result.items() if k != "last"), None)
    if not isinstance(rows, list):
        raise ValueError(f"Unexpected Kraken OHLC payload for {symbol}")

    candles: list[Candle] = []
    for row in rows:
        open_ms = int(row[0]) * 1000
        close_ms = open_ms + 86400 * 1000 - 1
        if close_ms >= now_ms:
            continue
        dt = datetime.fromtimestamp(open_ms / 1000.0, tz=timezone.utc)
        candles.append(
            Candle(
                date=dt.strftime("%Y-%m-%d"),
                open_time_ms=open_ms,
                close_time_ms=close_ms,
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[6]),
            )
        )
    candles.sort(key=lambda c: c.open_time_ms)
    return candles[-limit:]


def fetch_closed_daily_candles(
    symbol: str,
    limit: int = 200,
    interval: str = "1d",
    now_ms: int | None = None,
) -> tuple[list[Candle], str]:
    """Fetch closed daily OHLCV candles with Binance Vision primary and fallbacks."""
    current_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    errors: list[str] = []

    for endpoint in BINANCE_ENDPOINTS:
        try:
            candles = _fetch_binance_klines(endpoint, symbol, interval, limit, current_ms)
            if len(candles) >= 60:
                source = "binance-vision" if "binance.vision" in endpoint else "binance"
                return candles, source
            errors.append(f"{endpoint}: only {len(candles)} closed candles")
        except Exception as exc:
            errors.append(f"{endpoint}: {exc}")

    if interval == "1d":
        try:
            candles = _fetch_kraken_daily(symbol, limit, current_ms)
            if len(candles) >= 60:
                return candles, "kraken"
            errors.append(f"kraken: only {len(candles)} closed candles")
        except Exception as exc:
            errors.append(f"kraken: {exc}")

    raise RuntimeError(f"All market data sources failed for {symbol}: {'; '.join(errors)}")
