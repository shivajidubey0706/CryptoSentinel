"""Market data endpoints: overview, coin table, coin detail, candle history."""

from __future__ import annotations

from typing import Literal

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request

from app.coins import COIN_REGISTRY
from app.config import settings
from app.deps import limiter, parse_date
from app.routers._util import clean, coin_symbol, records
from app.services import indicators as ti
from app.services import market_store, scheduler

router = APIRouter(prefix="/api/v1/market", tags=["market"])

ATTRIBUTION = {
    "coingecko": "Market cap, supply and market-wide volume: CoinGecko (https://www.coingecko.com)",
    "binance": "Exchange prices, candles, volume and trade counts: Binance spot market data",
    "coinbase": "Fallback candles and prices: Coinbase Exchange",
}

SORT_KEYS = {
    "rank": lambda r: (r["market"] or {}).get("market_cap_rank") or 10_000,
    "price": lambda r: (r["price"] or {}).get("value"),
    "change_24h": lambda r: (r["price"] or {}).get("change_pct_24h"),
    "change_7d": lambda r: (r["market"] or {}).get("change_pct_7d"),
    "market_cap": lambda r: (r["market"] or {}).get("market_cap_usd"),
    "volume": lambda r: (r["market"] or {}).get("volume_24h_usd"),
    "name": lambda r: r["name"].lower(),
}


@router.get("/overview")
@limiter.limit("120/minute")
def overview(request: Request):
    scheduler.catch_up_in_background()
    data = market_store.coins_overview()
    rows = data["coins"]
    with_change = [r for r in rows if r["price"] and r["price"].get("change_pct_24h") is not None]
    by_change = sorted(with_change, key=lambda r: r["price"]["change_pct_24h"])
    caps = [r["market"]["market_cap_usd"] for r in rows if r["market"] and r["market"].get("market_cap_usd")]
    vols = [r["market"]["volume_24h_usd"] for r in rows if r["market"] and r["market"].get("volume_24h_usd")]
    stale = [r["symbol"] for r in rows if r["price"] and r["price"]["freshness"] == "stale"]
    btc = next((r for r in rows if r["symbol"] == "BTC"), None)
    brief = lambda r: {"symbol": r["symbol"], "name": r["name"], "change_pct_24h": r["price"]["change_pct_24h"], "price": r["price"]["value"]}  # noqa: E731
    return clean({
        "tracked_coins": len(rows),
        "tracked_market_cap_usd": sum(caps) if caps else None,
        "tracked_volume_24h_usd": sum(vols) if vols else None,
        "btc_dominance_of_tracked": (btc["market"]["market_cap_usd"] / sum(caps)) if btc and btc["market"] and caps else None,
        "advancers": sum(1 for r in with_change if r["price"]["change_pct_24h"] > 0),
        "decliners": sum(1 for r in with_change if r["price"]["change_pct_24h"] < 0),
        "top_gainers": [brief(r) for r in by_change[::-1][:3]],
        "top_losers": [brief(r) for r in by_change[:3]],
        "stale_symbols": stale,
        "refreshed": data["refreshed"],
        "coins": rows,
        "notes": {"aggregates": "Totals cover only the coins tracked here, not the whole crypto market."},
        "attribution": ATTRIBUTION,
    })


@router.get("/coins")
@limiter.limit("120/minute")
def coins(request: Request,
          q: str | None = Query(None, max_length=40, description="search by symbol or name"),
          sort: Literal["rank", "price", "change_24h", "change_7d", "market_cap", "volume", "name"] = "rank",
          order: Literal["asc", "desc"] | None = None,
          limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    rows = market_store.coins_overview()["coins"]
    if q:
        needle = q.strip().lower()
        rows = [r for r in rows if needle in r["symbol"].lower() or needle in r["name"].lower()]
    key = SORT_KEYS[sort]
    order = order or ("asc" if sort in {"rank", "name"} else "desc")
    present = [r for r in rows if key(r) is not None]
    missing = [r for r in rows if key(r) is None]
    rows = sorted(present, key=key, reverse=order == "desc") + missing  # unknown values always last
    return clean({"total": len(rows), "limit": limit, "offset": offset, "sort": sort, "order": order,
                  "coins": rows[offset: offset + limit], "attribution": ATTRIBUTION})


@router.get("/coins/{symbol}")
@limiter.limit("120/minute")
def coin_detail(request: Request, symbol: str):
    symbol = coin_symbol(symbol)
    refreshed = market_store.ensure_fresh()
    row = market_store.coin_row(symbol, market_store.latest_tickers().get(symbol), market_store.latest_snapshots().get(symbol),
                                market_store.last_candles().get(symbol), refreshed)
    df = market_store.candles(symbol)
    if df.empty:
        return clean({**row, "risk": {"available": False}, "summary": {"available": False},
                      "data_quality": {"days": 0}, "note": "No candles stored yet. Run the market backfill."})
    ind = ti.indicator_frame(df)
    btc = market_store.candles("BTC")["close"] if symbol != "BTC" else None
    return clean({
        **row,
        "risk": ti.risk_summary(df, btc),
        "summary": ti.market_summary(df, ind),
        "data_quality": market_store.data_quality(symbol),
        "attribution": ATTRIBUTION,
    })


@router.get("/coins/{symbol}/history")
@limiter.limit("120/minute")
def coin_history(request: Request, symbol: str, start: str | None = None, end: str | None = None,
                 indicators: bool = True, limit: int = Query(4000, ge=1, le=5000), offset: int = Query(0, ge=0)):
    """Completed daily candles (UTC) with optional indicators. Indicators are
    computed on the full history before slicing, so the first rows of a range
    are correct."""
    symbol = coin_symbol(symbol)
    start, end = parse_date(start, "start"), parse_date(end, "end")
    if start and end and start > end:
        raise HTTPException(422, "start must be on or before end")
    df = market_store.candles(symbol)
    if df.empty:
        raise HTTPException(404, f"No candles stored for {symbol}. Run: python scripts/pipeline.py backfill")
    df["return_1d"] = df["close"] / df["close"].shift(1) - 1
    if indicators:
        df = df.join(ti.indicator_frame(df))
    sliced = df.loc[start:end] if (start or end) else df
    total = len(sliced)
    page = sliced.iloc[offset: offset + limit].reset_index()
    page["date"] = page["date"].dt.strftime("%Y-%m-%d")
    return {
        "symbol": symbol, "name": COIN_REGISTRY[symbol].name,
        "timezone": "UTC; each candle covers 00:00–24:00 UTC of its date and is stored only after the day closes",
        "total": total, "limit": limit, "offset": offset,
        "missing_days": int(sliced["close"].isna().sum()),
        "rows": records(page.astype(object).where(pd.notna(page), None)),
        "columns_note": {
            "quote_volume": "volume on this exchange pair in the quote currency (USDT on Binance, USD on Coinbase)",
            "base_volume": "number of coins traded on this exchange pair",
            "trade_count": "number of executed trades on this exchange pair (Binance only)",
        },
    }


@router.get("/providers/attribution")
def attribution():
    return {"attribution": ATTRIBUTION, "coins": list(settings.coins)}
