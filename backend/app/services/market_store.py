"""Ingestion, storage and read models for the coin platform.

Three kinds of data, kept apart because they mean different things:
- ohlcv_daily        completed UTC-day candles from one exchange pair
                     (history; used for charts, indicators and models)
- exchange_tickers   rolling 24 h ticker from one exchange (latest trade price)
- market_snapshots   CoinGecko market-wide aggregates (market cap, supply,
                     volume across exchanges)

Nothing is ever synthesised. When every provider fails, readers get the last
stored value with its timestamp and a `stale` flag.

Freshness labels returned to clients:
- live    fetched from the provider during this request
- cached  stored value younger than STALE_AFTER_SECONDS
- stale   stored value older than that (shown with a warning)
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from app.coins import COIN_REGISTRY
from app.config import settings
from app.db import get_conn, utc_now
from app.services import http, jobs, providers
from app.services.jobs import JobRun, job_lock, provider_call

log = logging.getLogger("cryptosentinel.market_store")

PAIR = {
    "binance": lambda c: (c.binance_symbol, "USDT"),
    "coinbase": lambda c: (c.coinbase_product, "USD"),
}
FETCH = {"binance": providers.fetch_binance_daily, "coinbase": providers.fetch_coinbase_daily}


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def freshness(ts: str | None, refreshed_now: bool = False) -> dict:
    when = _parse(ts)
    if when is None:
        return {"as_of": None, "age_seconds": None, "freshness": "missing"}
    age = int((datetime.now(timezone.utc) - when).total_seconds())
    label = "live" if refreshed_now else ("cached" if age <= settings.stale_after_seconds else "stale")
    return {"as_of": ts, "age_seconds": age, "freshness": label}


def last_completed_day() -> date:
    return datetime.now(timezone.utc).date() - timedelta(days=1)


def expected_candle_day(now: datetime | None = None) -> date:
    """Newest UTC day whose candle should be stored by now: yesterday, or the
    day before until the daily refresh time has passed."""
    now = now or datetime.now(timezone.utc)
    hh, mm = (int(x) for x in settings.daily_refresh_utc.split(":"))
    return now.date() - timedelta(days=1 if (now.hour, now.minute) >= (hh, mm) else 2)


def coins_behind(now: datetime | None = None) -> list[str]:
    expected = expected_candle_day(now).isoformat()
    with get_conn() as conn:
        last = {r["symbol"]: r["d"] for r in conn.execute("SELECT symbol, MAX(date) AS d FROM ohlcv_daily GROUP BY symbol").fetchall()}
    return [s for s in settings.coins if last.get(s, "") < expected]


# ── Candles ────────────────────────────────────────────────────────────────

def store_candles(symbol: str, provider: str, candles: list[dict]) -> tuple[int, int]:
    if not candles:
        return 0, 0
    pair, quote = PAIR[provider](COIN_REGISTRY[symbol])
    fetched = utc_now()
    with get_conn() as conn:
        existing = {r["date"] for r in conn.execute(
            "SELECT date FROM ohlcv_daily WHERE symbol=? AND provider=? AND date BETWEEN ? AND ?",
            (symbol, provider, candles[0]["date"], candles[-1]["date"]),
        ).fetchall()}
        conn.executemany(
            """INSERT INTO ohlcv_daily(symbol, date, provider, pair, quote_currency, open, high, low, close,
                   base_volume, quote_volume, trade_count, taker_buy_quote_volume, fetched_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(symbol, date, provider) DO UPDATE SET open=excluded.open, high=excluded.high,
                 low=excluded.low, close=excluded.close, base_volume=excluded.base_volume,
                 quote_volume=excluded.quote_volume, trade_count=excluded.trade_count,
                 taker_buy_quote_volume=excluded.taker_buy_quote_volume, fetched_at=excluded.fetched_at""",
            [(symbol, c["date"], provider, pair, quote, c["open"], c["high"], c["low"], c["close"],
              c["base_volume"], c["quote_volume"], c["trade_count"], c["taker_buy_quote_volume"], fetched)
             for c in candles],
        )
    inserted = sum(1 for c in candles if c["date"] not in existing)
    return inserted, len(candles) - inserted


def _last_date(symbol: str, provider: str | None = None) -> date | None:
    q = "SELECT MAX(date) AS d FROM ohlcv_daily WHERE symbol=?" + (" AND provider=?" if provider else "")
    with get_conn() as conn:
        row = conn.execute(q, (symbol, provider) if provider else (symbol,)).fetchone()
    return date.fromisoformat(row["d"]) if row and row["d"] else None


def update_candles(symbols: list[str] | None = None, trigger: str = "cli", job: str = "backfill",
                   overlap_days: int = 2) -> dict:
    """Resumable, idempotent candle update. For each coin, providers are tried
    in order; each starts from the day after its own last stored candle
    (minus a small overlap, so a late correction is picked up) or from
    BACKFILL_START. A fallback provider only fills days after the newest
    candle from any provider, so it never overwrites the primary series.
    A provider that answers without the newest completed day (a delisted or
    halted pair, a late candle) does not count as success: the next is tried."""
    with job_lock("candles"), JobRun(job, trigger) as run:
        end = last_completed_day()
        for symbol in symbols or list(settings.coins):
            coin_report: dict = {"errors": []}
            for i, provider in enumerate(settings.ohlcv_providers):
                pair, _ = PAIR[provider](COIN_REGISTRY[symbol])
                if not pair:
                    continue
                own_last = _last_date(symbol, provider)
                any_last = _last_date(symbol)
                if i == 0 or own_last is not None:
                    start = (own_last - timedelta(days=overlap_days)) if own_last else date.fromisoformat(settings.backfill_start)
                else:
                    start = (any_last + timedelta(days=1)) if any_last else date.fromisoformat(settings.backfill_start)
                if own_last and own_last >= end:
                    coin_report.update({"provider": provider, "status": "up_to_date", "last_date": own_last.isoformat()})
                    break
                try:
                    with provider_call(provider):
                        candles, rejected = FETCH[provider](symbol, start, end)
                    ins, upd = store_candles(symbol, provider, candles)
                    run.n_inserted += ins
                    run.n_updated += upd
                    newest = _last_date(symbol)
                    current = bool(newest and newest >= end)
                    coin_report.update({"provider": provider, "status": "ok" if current else "behind", "fetched": len(candles),
                                        "inserted": ins, "updated": upd, "rejected": rejected, "from": start.isoformat(),
                                        "last_date": newest.isoformat() if newest else None})
                    if current:
                        break
                    coin_report["errors"].append(f"{provider}: no valid candle for {end.isoformat()}")
                except Exception as exc:  # noqa: BLE001 — record and try the next provider
                    coin_report["errors"].append(f"{provider}: {exc}")
                    log.warning("candle update failed for %s via %s: %s", symbol, provider, exc)
            if "status" not in coin_report:
                coin_report["status"] = "failed"
            run.details[symbol] = coin_report
        failed = [s for s, r in run.details.items() if r["status"] == "failed"]
        behind = [s for s, r in run.details.items() if r["status"] == "behind"]
        if failed or behind:
            run.status = "error" if len(failed) == len(run.details) else "partial"
            run.error = "; ".join(filter(None, [
                f"no provider succeeded for: {', '.join(failed)}" if failed else "",
                f"no provider had the candle of {end.isoformat()} for: {', '.join(behind)}" if behind else ""]))
        return {"job_id": run.id, "status": run.status, "inserted": run.n_inserted, "updated": run.n_updated, "coins": run.details}


def candles(symbol: str, start: str | None = None, end: str | None = None) -> pd.DataFrame:
    """One daily series per coin on a complete calendar index. For each day the
    first provider in OHLCV_PROVIDERS that has a candle wins; days nobody
    covers stay NaN (a gap is never filled or interpolated)."""
    q = "SELECT * FROM ohlcv_daily WHERE symbol=?"
    params: list = [symbol]
    if start:
        q += " AND date >= ?"; params.append(start)
    if end:
        q += " AND date <= ?"; params.append(end)
    with get_conn() as conn:
        raw = pd.read_sql_query(q, conn, params=params)
    cols = ["open", "high", "low", "close", "base_volume", "quote_volume", "trade_count", "taker_buy_quote_volume",
            "provider", "pair", "quote_currency"]
    if raw.empty:
        return pd.DataFrame(columns=cols, index=pd.DatetimeIndex([], name="date"))
    rank = {p: i for i, p in enumerate(settings.ohlcv_providers)}
    raw["rank"] = raw["provider"].map(rank).fillna(99)
    raw = raw.sort_values(["date", "rank"]).drop_duplicates("date", keep="first")
    raw["date"] = pd.to_datetime(raw["date"])
    raw = raw.set_index("date")
    full = pd.date_range(raw.index.min(), raw.index.max(), freq="D", name="date")
    return raw.reindex(full)[cols]


def candle_coverage() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT symbol, provider, MIN(date) AS first, MAX(date) AS last, COUNT(*) AS n, MAX(fetched_at) AS fetched_at
               FROM ohlcv_daily GROUP BY symbol, provider ORDER BY symbol, provider"""
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        span = (date.fromisoformat(d["last"]) - date.fromisoformat(d["first"])).days + 1
        d["missing_days"] = span - d["n"]
        out.append(d)
    return out


# ── Tickers and snapshots ──────────────────────────────────────────────────

def refresh_tickers(trigger: str = "cli", max_wait: float = 60.0) -> dict:
    lock = job_lock("tickers")
    if not lock.acquire(blocking=False):
        return {"status": "busy"}
    try:
        with JobRun("quotes", trigger) as run:
            wanted = list(settings.coins)
            got: list[dict] = []
            errors = []
            try:
                with provider_call("binance"):
                    got = [{**t, "provider": "binance"} for t in providers.fetch_binance_tickers(wanted, max_wait=max_wait)]
            except Exception as exc:  # noqa: BLE001
                errors.append(f"binance: {exc}")
            missing = [s for s in wanted if s not in {t["symbol"] for t in got}]
            if missing and "coinbase" in settings.ohlcv_providers:
                try:
                    with provider_call("coinbase"):
                        extra = providers.fetch_coinbase_tickers(missing, max_wait=max_wait)
                    for t in extra:
                        t["provider"] = "coinbase"
                    got += extra
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"coinbase: {exc}")
            now = utc_now()
            with get_conn() as conn:
                conn.executemany(
                    """INSERT INTO exchange_tickers(symbol, provider, pair, quote_currency, fetched_at, window_close_at, last_price,
                           change_24h, change_pct_24h, high_24h, low_24h, base_volume_24h, quote_volume_24h, trade_count_24h)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(symbol, provider) DO UPDATE SET pair=excluded.pair, quote_currency=excluded.quote_currency,
                         fetched_at=excluded.fetched_at, window_close_at=excluded.window_close_at, last_price=excluded.last_price,
                         change_24h=excluded.change_24h, change_pct_24h=excluded.change_pct_24h, high_24h=excluded.high_24h,
                         low_24h=excluded.low_24h, base_volume_24h=excluded.base_volume_24h,
                         quote_volume_24h=excluded.quote_volume_24h, trade_count_24h=excluded.trade_count_24h""",
                    [(t["symbol"], t["provider"], t["pair"], t["quote_currency"], now, t["window_close_at"], t["last_price"],
                      t["change_24h"], t["change_pct_24h"], t["high_24h"], t["low_24h"], t["base_volume_24h"],
                      t["quote_volume_24h"], t["trade_count_24h"]) for t in got],
                )
            run.n_updated = len(got)
            run.details = {"received": len(got), "errors": errors}
            if errors:
                run.status = "partial" if got else "error"
                run.error = "; ".join(errors)[:500]
            return {"status": run.status, "received": len(got), "errors": errors}
    finally:
        lock.release()


def refresh_snapshots(trigger: str = "cli", max_wait: float = 60.0, force: bool = False) -> dict:
    """CoinGecko market snapshot. Skipped (nothing is called, nothing stored)
    while CoinGecko is paused after an HTTP 429, unless `force`: asking again
    during the pause only keeps the limit active. The stored snapshot is then
    served with its real age."""
    until = 0.0 if force else jobs.cooldown_until("coingecko")
    if until:
        return {"status": "paused", "provider": "coingecko", "until": jobs.cooldown_text(until)}
    lock = job_lock("snapshots")
    if not lock.acquire(blocking=False):
        return {"status": "busy"}
    try:
        with JobRun("snapshots", trigger) as run:
            try:
                with provider_call("coingecko"):
                    rows = providers.fetch_coingecko_markets(list(settings.coins), max_wait=max_wait)
            except Exception as exc:  # noqa: BLE001
                run.status, run.error = "error", str(exc)[:500]
                return {"status": "error", "error": str(exc)}
            now = utc_now()
            cutoff = (datetime.now(timezone.utc) - timedelta(days=settings.snapshot_retention_days)).isoformat().replace("+00:00", "Z")
            fields = ["provider_updated_at", "price_usd", "market_cap_usd", "market_cap_rank", "fdv_usd", "volume_24h_usd",
                      "high_24h", "low_24h", "change_24h", "change_pct_24h", "change_pct_7d", "circulating_supply",
                      "total_supply", "max_supply", "ath", "ath_date", "image_url"]
            with get_conn() as conn:
                conn.executemany(
                    f"INSERT INTO market_snapshots(symbol, provider, fetched_at, {', '.join(fields)}) VALUES (?,?,?,{','.join('?' * len(fields))})",
                    [(r["symbol"], "coingecko", now, *[r[f] for f in fields]) for r in rows],
                )
                pruned = conn.execute("DELETE FROM market_snapshots WHERE fetched_at < ?", (cutoff,)).rowcount
            run.n_inserted = len(rows)
            run.details = {"received": len(rows), "pruned": pruned}
            return {"status": "ok", "received": len(rows), "pruned": pruned}
    finally:
        lock.release()


MIN_RETRY_SECONDS = 30  # read paths try a provider at most this often, even while it is failing
_last_attempt: dict[str, float] = {}


def _age_seconds(ts: str | None) -> float:
    when = _parse(ts)
    return (datetime.now(timezone.utc) - when).total_seconds() if when else float("inf")


def ensure_fresh() -> dict:
    """Called on read paths. Refreshes tickers / snapshots only when they are
    older than their TTL, with short back-off caps; if a refresh is already
    running or fails, the stored values are served with their age."""
    refreshed = {"tickers": False, "snapshots": False}
    with get_conn() as conn:
        t = conn.execute("SELECT MAX(fetched_at) AS t FROM exchange_tickers").fetchone()["t"]
        s = conn.execute("SELECT MAX(fetched_at) AS t FROM market_snapshots").fetchone()["t"]
    now = time.monotonic()
    if _age_seconds(t) > settings.quote_ttl_seconds and now - _last_attempt.get("tickers", -1e9) > MIN_RETRY_SECONDS:
        _last_attempt["tickers"] = now
        res = refresh_tickers(trigger="api", max_wait=2)
        refreshed["tickers"] = res.get("status") in {"ok", "partial"}
    if (_age_seconds(s) > settings.snapshot_ttl_seconds and now - _last_attempt.get("snapshots", -1e9) > MIN_RETRY_SECONDS
            and not jobs.cooldown_until("coingecko")):
        _last_attempt["snapshots"] = now
        res = refresh_snapshots(trigger="api", max_wait=2)
        refreshed["snapshots"] = res.get("status") == "ok"
    if now - _last_attempt.get("probe", -1e9) > 300:  # consider a probe sweep at most every 5 min
        _last_attempt["probe"] = now
        probe_in_background()
    return refreshed


# ── Reachability probes ─────────────────────────────────────────────────────
# A fallback provider is only called when the primary fails, so its last
# recorded result can be hours old. A cheap documented health endpoint is
# pinged for any provider not contacted within PROBE_INTERVAL, in a
# background thread (never blocking a page) and at most one sweep at a time.
PING = {
    "binance": "https://data-api.binance.vision/api/v3/ping",
    "coinbase": "https://api.exchange.coinbase.com/time",
    "coingecko": "https://api.coingecko.com/api/v3/ping",
}
PROBE_INTERVAL = 30 * 60
_probe_lock = threading.Lock()


def probe_providers(force: bool = False) -> dict[str, dict]:
    """Ping providers whose last contact (fetch or probe) is older than
    PROBE_INTERVAL (all of them with force=True). Returns the results."""
    if not _probe_lock.acquire(blocking=False):
        return {}
    try:
        seen = {r["provider"]: r for r in jobs.providers()}
        out = {}
        for name, url in PING.items():
            r = seen.get(name, {})
            if not force and r.get("paused_until"):
                continue  # a ping counts against the same limit
            last = max(filter(None, [r.get("last_attempt_at"), r.get("last_probe_at")]), default=None)
            if not force and last and _age_seconds(last) < PROBE_INTERVAL:
                continue
            started = time.perf_counter()
            try:
                http.get(url, retries=0, max_wait=0)
                res = {"ok": True, "ms": int((time.perf_counter() - started) * 1000), "error": None}
            except http.ProviderError as exc:
                res = {"ok": False, "ms": None, "error": str(exc)}
            jobs.record_probe(name, res["ok"], res["ms"], res["error"])
            out[name] = res
        return out
    finally:
        _probe_lock.release()


def probe_in_background() -> None:
    if _probe_lock.locked():
        return
    threading.Thread(target=probe_providers, name="provider-probe", daemon=True).start()


def latest_tickers() -> dict[str, dict]:
    rank = {p: i for i, p in enumerate(settings.ohlcv_providers)}
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM exchange_tickers").fetchall()]
    out: dict[str, dict] = {}
    for r in sorted(rows, key=lambda r: rank.get(r["provider"], 99)):
        # prefer the primary provider unless its ticker is stale and another is fresher
        cur = out.get(r["symbol"])
        if cur is None or (_age_seconds(cur["fetched_at"]) > settings.stale_after_seconds
                           and _age_seconds(r["fetched_at"]) < _age_seconds(cur["fetched_at"])):
            out[r["symbol"]] = r
    return out


def latest_snapshots() -> dict[str, dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT s.* FROM market_snapshots s
               JOIN (SELECT symbol, MAX(id) AS id FROM market_snapshots GROUP BY symbol) m ON m.id = s.id"""
        ).fetchall()
    return {r["symbol"]: dict(r) for r in rows}


def last_candles() -> dict[str, dict]:
    rank = {p: i for i, p in enumerate(settings.ohlcv_providers)}
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT o.* FROM ohlcv_daily o
               JOIN (SELECT symbol, provider, MAX(date) AS d FROM ohlcv_daily GROUP BY symbol, provider) m
               ON m.symbol=o.symbol AND m.provider=o.provider AND m.d=o.date"""
        ).fetchall()
    out: dict[str, dict] = {}
    for r in sorted((dict(r) for r in rows), key=lambda r: (r["date"], -rank.get(r["provider"], 99))):
        out[r["symbol"]] = r  # newest date wins, then primary provider
    return out


def coin_row(symbol: str, ticker: dict | None, snap: dict | None, candle: dict | None, refreshed: dict) -> dict:
    coin = COIN_REGISTRY[symbol]
    row: dict = {"symbol": symbol, "name": coin.name, "image_url": snap.get("image_url") if snap else None}
    if ticker:
        row["price"] = {
            "value": ticker["last_price"], "quote_currency": ticker["quote_currency"], "provider": ticker["provider"],
            "pair": ticker["pair"], "kind": "last trade on exchange",
            "change_24h": ticker["change_24h"], "change_pct_24h": ticker["change_pct_24h"],
            "high_24h": ticker["high_24h"], "low_24h": ticker["low_24h"],
            **freshness(ticker["fetched_at"], refreshed.get("tickers", False)),
        }
    elif snap:
        row["price"] = {
            "value": snap["price_usd"], "quote_currency": "USD", "provider": "coingecko", "pair": None,
            "kind": "volume-weighted market price", "change_24h": snap["change_24h"], "change_pct_24h": snap["change_pct_24h"],
            "high_24h": snap["high_24h"], "low_24h": snap["low_24h"],
            **freshness(snap["fetched_at"], refreshed.get("snapshots", False)),
        }
    else:
        row["price"] = None
    row["exchange_volume"] = {
        "provider": ticker["provider"], "pair": ticker["pair"], "base_volume_24h": ticker["base_volume_24h"],
        "quote_volume_24h": ticker["quote_volume_24h"], "quote_currency": ticker["quote_currency"],
        "trade_count_24h": ticker["trade_count_24h"],
        "note": "Volume and executed trades on this single exchange pair over the last rolling 24 h.",
    } if ticker else None
    row["market"] = {
        "provider": "coingecko", "price_usd": snap["price_usd"], "market_cap_usd": snap["market_cap_usd"],
        "market_cap_rank": snap["market_cap_rank"], "fdv_usd": snap["fdv_usd"], "volume_24h_usd": snap["volume_24h_usd"],
        "change_pct_24h": snap["change_pct_24h"], "change_pct_7d": snap["change_pct_7d"],
        "circulating_supply": snap["circulating_supply"], "total_supply": snap["total_supply"], "max_supply": snap["max_supply"],
        "ath": snap["ath"], "ath_date": snap["ath_date"], "provider_updated_at": snap["provider_updated_at"],
        "note": "Market-wide figures aggregated by CoinGecko across many exchanges (reported, not audited).",
        **freshness(snap["fetched_at"], refreshed.get("snapshots", False)),
    } if snap else None
    row["last_candle"] = {k: candle[k] for k in ("date", "open", "high", "low", "close", "quote_volume", "trade_count", "provider", "pair", "quote_currency")} if candle else None
    return row


def coins_overview(refresh: bool = True) -> dict:
    refreshed = ensure_fresh() if refresh else {}
    tickers, snaps, last = latest_tickers(), latest_snapshots(), last_candles()
    rows = [coin_row(s, tickers.get(s), snaps.get(s), last.get(s), refreshed) for s in settings.coins]
    return {"coins": rows, "refreshed": refreshed, "stale_after_seconds": settings.stale_after_seconds}


def data_quality(symbol: str) -> dict:
    df = candles(symbol)
    if df.empty:
        return {"symbol": symbol, "days": 0}
    have = df["close"].notna()
    providers_used = df["provider"].dropna().value_counts().to_dict()
    jumps = np.log(df["close"]).diff().abs()
    return {
        "symbol": symbol,
        "first": df.index.min().strftime("%Y-%m-%d"), "last": df.index.max().strftime("%Y-%m-%d"),
        "days": int(have.sum()), "missing_days": int((~have).sum()),
        "providers": providers_used,
        "extreme_moves": int((jumps > np.log(2)).sum()),  # |daily log return| > ln 2 flagged for review, not removed
    }
