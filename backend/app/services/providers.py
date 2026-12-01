"""Market-data provider clients for the coin platform.

Each fetcher returns plain records; the matching `normalise_*` function does
all parsing and validation and is unit-tested against the documented response
shapes, so nothing here ever invents a value. A provider that fails raises
http.ProviderError and the caller records it and tries the next provider.

Providers (all public, no key needed)
- Binance spot market data  https://data-api.binance.vision  (Binance's
  public-data host). Daily klines from the pair's listing day, paginated by
  1,000 candles; 24 h rolling tickers. Volumes are THIS EXCHANGE'S volumes in
  the pair currencies (BTCUSDT → BTC and USDT).
- Coinbase Exchange         https://api.exchange.coinbase.com
  Daily candles, at most 300 per request, USD pairs. Fallback when Binance
  is unreachable or region-blocked (HTTP 451). No trade counts.
- CoinGecko                 https://api.coingecko.com/api/v3
  Market-wide aggregates: price, market cap, rank, 24 h volume across
  exchanges, supply. Public API history is limited to 365 days, so it is not
  used for long candle history.
"""

from __future__ import annotations

import json
import math
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.coins import COIN_REGISTRY
from app.config import settings
from app.services import http

BINANCE = "https://data-api.binance.vision/api/v3"
COINBASE = "https://api.exchange.coinbase.com"
COINGECKO = "https://api.coingecko.com/api/v3"
DAY_MS = 86_400_000


def _finite(*values: Any) -> bool:
    try:
        return all(math.isfinite(float(v)) for v in values)
    except (TypeError, ValueError):
        return False


def valid_candle(o: float, h: float, l: float, c: float) -> bool:
    """A candle is usable only if every price is positive and finite and the
    high/low actually bound the open and close."""
    if not _finite(o, h, l, c) or min(o, h, l, c) <= 0:
        return False
    return h >= max(o, c, l) and l <= min(o, c, h)


def _iso_ms(ms: float) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _day(ms: float) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


# ── Binance ────────────────────────────────────────────────────────────────

def normalise_binance_klines(rows: Any, now_ms: float | None = None) -> tuple[list[dict], int]:
    """Returns (candles, n_rejected). Candles whose close time is in the
    future (the running UTC day) are dropped, as are invalid ones."""
    if not isinstance(rows, list):
        raise http.ProviderError("Binance klines: unexpected response shape")
    now_ms = now_ms if now_ms is not None else time.time() * 1000
    out, rejected = [], 0
    for r in rows:
        try:
            open_ms, o, h, l, c, base_vol, close_ms, quote_vol, trades, _tbb, tbq = r[:11]
            o, h, l, c = float(o), float(h), float(l), float(c)
        except (TypeError, ValueError, IndexError):
            rejected += 1
            continue
        if close_ms > now_ms:
            continue  # still open
        if open_ms % DAY_MS != 0 or not valid_candle(o, h, l, c):
            rejected += 1
            continue
        out.append({
            "date": _day(open_ms), "open": o, "high": h, "low": l, "close": c,
            "base_volume": float(base_vol), "quote_volume": float(quote_vol),
            "trade_count": int(trades), "taker_buy_quote_volume": float(tbq),
        })
    return out, rejected


def fetch_binance_daily(symbol: str, start: date, end: date | None = None) -> tuple[list[dict], int]:
    """All completed daily candles from `start` (inclusive), paginated."""
    pair = COIN_REGISTRY[symbol].binance_symbol
    if not pair:
        raise http.ProviderError(f"{symbol} has no Binance pair")
    start_ms = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp() * 1000)
    end_ms = int(datetime.combine(end, datetime.min.time(), tzinfo=timezone.utc).timestamp() * 1000) + DAY_MS - 1 if end else None
    candles, rejected = [], 0
    for _ in range(20):  # 20 × 1,000 days is far more than any pair's history
        params = {"symbol": pair, "interval": "1d", "startTime": str(start_ms), "limit": "1000"}
        if end_ms:
            params["endTime"] = str(end_ms)
        rows = http.get(f"{BINANCE}/klines", params=params)
        page, bad = normalise_binance_klines(rows)
        candles += page
        rejected += bad
        if not isinstance(rows, list) or len(rows) < 1000:
            break
        start_ms = int(rows[-1][0]) + DAY_MS
    return _dedupe(candles), rejected


def normalise_binance_tickers(rows: Any) -> list[dict]:
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        raise http.ProviderError("Binance ticker: unexpected response shape")
    by_pair = {c.binance_symbol: c.symbol for c in COIN_REGISTRY.values() if c.binance_symbol}
    out = []
    for r in rows:
        symbol = by_pair.get(r.get("symbol"))
        if not symbol or not _finite(r.get("lastPrice")) or float(r["lastPrice"]) <= 0:
            continue
        pct = float(r["priceChangePercent"]) / 100 if _finite(r.get("priceChangePercent")) else None
        out.append({
            "symbol": symbol, "pair": r["symbol"], "quote_currency": "USDT",
            "window_close_at": _iso_ms(r["closeTime"]) if _finite(r.get("closeTime")) else None,
            "last_price": float(r["lastPrice"]),
            "change_24h": float(r["priceChange"]) if _finite(r.get("priceChange")) else None,
            "change_pct_24h": pct,
            "high_24h": float(r["highPrice"]) if _finite(r.get("highPrice")) else None,
            "low_24h": float(r["lowPrice"]) if _finite(r.get("lowPrice")) else None,
            "base_volume_24h": float(r["volume"]) if _finite(r.get("volume")) else None,
            "quote_volume_24h": float(r["quoteVolume"]) if _finite(r.get("quoteVolume")) else None,
            "trade_count_24h": int(r["count"]) if _finite(r.get("count")) else None,
        })
    return out


def fetch_binance_tickers(symbols: list[str], max_wait: float = 60.0) -> list[dict]:
    pairs = [COIN_REGISTRY[s].binance_symbol for s in symbols if COIN_REGISTRY[s].binance_symbol]
    rows = http.get(f"{BINANCE}/ticker/24hr", params={"symbols": json.dumps(pairs, separators=(",", ":"))},
                    retries=1, max_wait=max_wait)
    return normalise_binance_tickers(rows)


# ── Coinbase ───────────────────────────────────────────────────────────────

def normalise_coinbase_candles(rows: Any, now: datetime | None = None) -> tuple[list[dict], int]:
    """Coinbase rows are [time, low, high, open, close, volume] with `time`
    the bucket start (UTC seconds), newest first."""
    if not isinstance(rows, list):
        raise http.ProviderError("Coinbase candles: unexpected response shape")
    today = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
    out, rejected = [], 0
    for r in rows:
        try:
            ts, l, h, o, c, vol = r[:6]
            o, h, l, c = float(o), float(h), float(l), float(c)
        except (TypeError, ValueError, IndexError):
            rejected += 1
            continue
        day = _day(ts * 1000)
        if day >= today:
            continue  # running day
        if ts % 86_400 != 0 or not valid_candle(o, h, l, c):
            rejected += 1
            continue
        out.append({"date": day, "open": o, "high": h, "low": l, "close": c,
                    "base_volume": float(vol) if _finite(vol) else None,
                    "quote_volume": None, "trade_count": None, "taker_buy_quote_volume": None})
    return sorted(out, key=lambda x: x["date"]), rejected


def fetch_coinbase_daily(symbol: str, start: date, end: date | None = None) -> tuple[list[dict], int]:
    product = COIN_REGISTRY[symbol].coinbase_product
    if not product:
        raise http.ProviderError(f"{symbol} has no Coinbase USD product")
    end = end or datetime.now(timezone.utc).date() - timedelta(days=1)
    candles, rejected, cursor = [], 0, start
    while cursor <= end:
        window_end = min(cursor + timedelta(days=299), end)
        rows = http.get(f"{COINBASE}/products/{product}/candles",
                        params={"granularity": "86400", "start": f"{cursor.isoformat()}T00:00:00Z",
                                "end": f"{window_end.isoformat()}T23:59:59Z"})
        page, bad = normalise_coinbase_candles(rows)
        candles += page
        rejected += bad
        cursor = window_end + timedelta(days=1)
        time.sleep(0.15)  # stay well inside Coinbase's public rate limit
    return _dedupe(candles), rejected


def fetch_coinbase_tickers(symbols: list[str], max_wait: float = 60.0) -> list[dict]:
    """Fallback ticker: /products/{id}/stats gives 24 h open/high/low/last/volume."""
    out = []
    for s in symbols:
        product = COIN_REGISTRY[s].coinbase_product
        if not product:
            continue
        r = http.get(f"{COINBASE}/products/{product}/stats", retries=1, max_wait=max_wait)
        if not _finite(r.get("last"), r.get("open")) or float(r["last"]) <= 0:
            continue
        last, open_ = float(r["last"]), float(r["open"])
        out.append({
            "symbol": s, "pair": product, "quote_currency": "USD", "window_close_at": None, "last_price": last,
            "change_24h": last - open_, "change_pct_24h": last / open_ - 1 if open_ > 0 else None,
            "high_24h": float(r["high"]) if _finite(r.get("high")) else None,
            "low_24h": float(r["low"]) if _finite(r.get("low")) else None,
            "base_volume_24h": float(r["volume"]) if _finite(r.get("volume")) else None,
            "quote_volume_24h": None, "trade_count_24h": None,
        })
    return out


# ── CoinGecko ──────────────────────────────────────────────────────────────

def normalise_coingecko_markets(rows: Any) -> list[dict]:
    if not isinstance(rows, list):
        raise http.ProviderError("CoinGecko markets: unexpected response shape")
    by_id = {c.coingecko_id: c.symbol for c in COIN_REGISTRY.values()}

    def num(v):
        return float(v) if _finite(v) else None

    out = []
    for r in rows:
        symbol = by_id.get(r.get("id"))
        if not symbol or num(r.get("current_price")) is None:
            continue
        pct24 = num(r.get("price_change_percentage_24h_in_currency", r.get("price_change_percentage_24h")))
        pct7 = num(r.get("price_change_percentage_7d_in_currency"))
        out.append({
            "symbol": symbol, "provider_updated_at": r.get("last_updated"),
            "price_usd": num(r.get("current_price")), "market_cap_usd": num(r.get("market_cap")),
            "market_cap_rank": int(r["market_cap_rank"]) if _finite(r.get("market_cap_rank")) else None,
            "fdv_usd": num(r.get("fully_diluted_valuation")), "volume_24h_usd": num(r.get("total_volume")),
            "high_24h": num(r.get("high_24h")), "low_24h": num(r.get("low_24h")),
            "change_24h": num(r.get("price_change_24h")),
            "change_pct_24h": pct24 / 100 if pct24 is not None else None,
            "change_pct_7d": pct7 / 100 if pct7 is not None else None,
            "circulating_supply": num(r.get("circulating_supply")), "total_supply": num(r.get("total_supply")),
            "max_supply": num(r.get("max_supply")), "ath": num(r.get("ath")), "ath_date": r.get("ath_date"),
            "image_url": r.get("image") if isinstance(r.get("image"), str) and r["image"].startswith("https://") else None,
        })
    return out


def fetch_coingecko_markets(symbols: list[str], max_wait: float = 60.0) -> list[dict]:
    ids = ",".join(COIN_REGISTRY[s].coingecko_id for s in symbols)
    headers = {"x-cg-demo-api-key": settings.coingecko_api_key} if settings.coingecko_api_key else None
    rows = http.get(f"{COINGECKO}/coins/markets",
                    params={"vs_currency": "usd", "ids": ids, "per_page": "250", "price_change_percentage": "24h,7d"},
                    headers=headers, retries=1, max_wait=max_wait)
    return normalise_coingecko_markets(rows)


def _dedupe(candles: list[dict]) -> list[dict]:
    by_day = {c["date"]: c for c in candles}
    return [by_day[d] for d in sorted(by_day)]
