"""Read-only audit of the stored daily candles (ohlcv_daily).

Checks, per coin and provider: row counts, duplicate keys, date format and
UTC-day alignment, rows dated in the future or for the still-open UTC day,
calendar gaps (reported, never filled), non-finite or non-positive prices,
impossible OHLC relationships, negative volumes / trade counts, and that the
coverage summary used by /data-status matches the raw rows. With --live it
also compares the newest stored BTC candle with Binance's newest completed
daily candle.

    python scripts/audit_candles.py [--json] [--live]
"""

from __future__ import annotations

import json
import math
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import get_conn  # noqa: E402
from app.services import market_store  # noqa: E402


def audit() -> dict:
    today = datetime.now(timezone.utc).date()
    last_complete = market_store.last_completed_day()
    with get_conn() as conn:
        rows = conn.execute("SELECT symbol, date, provider, open, high, low, close, base_volume, quote_volume, trade_count FROM ohlcv_daily").fetchall()
        dup_keys = conn.execute("SELECT COUNT(*) FROM (SELECT symbol, date, provider FROM ohlcv_daily GROUP BY 1,2,3 HAVING COUNT(*) > 1)").fetchone()[0]
        both = conn.execute("SELECT COUNT(*) FROM (SELECT symbol, date FROM ohlcv_daily GROUP BY 1,2 HAVING COUNT(DISTINCT provider) > 1)").fetchone()[0]
    by: dict[tuple[str, str], list] = {}
    problems: dict[str, list] = {k: [] for k in ("bad_date", "future_or_open_day", "non_finite", "non_positive_price",
                                                  "high_below_open_close", "low_above_open_close", "high_below_low", "negative_volume")}
    for r in rows:
        key = (r["symbol"], r["provider"])
        by.setdefault(key, []).append(r["date"])
        tag = f"{r['symbol']}/{r['provider']}/{r['date']}"
        try:
            d = date.fromisoformat(r["date"])
            if len(r["date"]) != 10:
                raise ValueError
        except ValueError:
            problems["bad_date"].append(tag)
            continue
        if d > last_complete:
            problems["future_or_open_day"].append(tag)
        o, h, lo, c = (r[k] for k in ("open", "high", "low", "close"))
        if any(v is None or not math.isfinite(v) for v in (o, h, lo, c)):
            problems["non_finite"].append(tag)
            continue
        if min(o, h, lo, c) <= 0:
            problems["non_positive_price"].append(tag)
        if h < max(o, c) - 1e-9 * h:
            problems["high_below_open_close"].append(tag)
        if lo > min(o, c) + 1e-9 * lo:
            problems["low_above_open_close"].append(tag)
        if h < lo:
            problems["high_below_low"].append(tag)
        for v in (r["base_volume"], r["quote_volume"], r["trade_count"]):
            if v is not None and (not math.isfinite(v) or v < 0):
                problems["negative_volume"].append(tag)
                break

    series = []
    for (sym, prov), dates in sorted(by.items()):
        ds = sorted(date.fromisoformat(x) for x in dates if len(x) == 10)
        expected = (ds[-1] - ds[0]).days + 1
        gaps, prev = [], ds[0]
        for d in ds[1:]:
            if (d - prev).days > 1:
                gaps.append([str(prev + timedelta(days=1)), str(d - timedelta(days=1))])
            prev = d
        series.append({"symbol": sym, "provider": prov, "rows": len(ds), "first": str(ds[0]), "last": str(ds[-1]),
                       "calendar_days": expected, "missing_days": expected - len(ds), "gaps": gaps[:10],
                       "behind_last_completed_day": (last_complete - ds[-1]).days})

    # the merged series the app actually uses (provider priority, complete calendar)
    merged = []
    for sym in sorted({s for s, _ in by}):
        df = market_store.candles(sym)
        merged.append({"symbol": sym, "days": len(df), "missing_days": int(df["close"].isna().sum()),
                       "first": df.index.min().strftime("%Y-%m-%d"), "last": df.index.max().strftime("%Y-%m-%d"),
                       "ordered": bool(df.index.is_monotonic_increasing), "unique_days": bool(df.index.is_unique)})

    coverage = {(c["symbol"], c["provider"]): c for c in market_store.candle_coverage()}
    cov_mismatch = [f"{s['symbol']}/{s['provider']}" for s in series
                    if (c := coverage.get((s["symbol"], s["provider"]))) is None or c["n"] != s["rows"] or c["first"] != s["first"] or c["last"] != s["last"]]
    return {
        "checked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), "today_utc": str(today),
        "last_completed_utc_day": str(last_complete), "rows": len(rows), "duplicate_keys": dup_keys,
        "days_with_two_providers": both, "problem_counts": {k: len(v) for k, v in problems.items()},
        "problem_examples": {k: v[:5] for k, v in problems.items() if v},
        "series": series, "merged": merged, "coverage_summary_mismatches": cov_mismatch,
    }


def live_check() -> dict:
    """Newest completed Binance BTCUSDT daily candle vs the stored one."""
    from app.services import http
    k = http.get("https://data-api.binance.vision/api/v3/klines", params={"symbol": "BTCUSDT", "interval": "1d", "limit": 3}, retries=1)
    now_ms = datetime.now(timezone.utc).timestamp() * 1000
    completed = [x for x in k if x[6] < now_ms]
    last = completed[-1]
    day = datetime.fromtimestamp(last[0] / 1000, timezone.utc).strftime("%Y-%m-%d")
    with get_conn() as conn:
        row = conn.execute("SELECT open, high, low, close FROM ohlcv_daily WHERE symbol='BTC' AND provider='binance' AND date=?", (day,)).fetchone()
    provider = [float(x) for x in last[1:5]]
    return {"binance_latest_completed_day": day, "stored": dict(row) if row else None,
            "matches": bool(row) and all(abs(a - b) < 1e-6 for a, b in zip(provider, (row["open"], row["high"], row["low"], row["close"])))}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    rep = audit()
    if "--live" in sys.argv:
        rep["live"] = live_check()
    if "--json" in sys.argv:
        print(json.dumps(rep, indent=1))
    else:
        print(f"{rep['rows']} candles · duplicate keys {rep['duplicate_keys']} · last completed UTC day {rep['last_completed_utc_day']}")
        print("problems:", rep["problem_counts"])
        for s in rep["series"]:
            print(f"  {s['symbol']:<5}{s['provider']:<9}{s['rows']:>6} rows {s['first']} → {s['last']}  missing {s['missing_days']}  behind {s['behind_last_completed_day']}d")
        print("merged series:", [(m["symbol"], m["missing_days"], m["ordered"], m["unique_days"]) for m in rep["merged"]])
        print("coverage summary mismatches:", rep["coverage_summary_mismatches"] or "none")
        if "live" in rep:
            print("live:", rep["live"])
