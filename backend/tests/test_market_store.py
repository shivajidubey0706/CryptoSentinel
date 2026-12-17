"""Candle storage, resumable updates, provider fallback and freshness. Provider
calls are replaced with stubs; nothing reaches the network."""

from datetime import date, timedelta

import numpy as np
import pytest

from app.services import http, market_store
from tests.conftest import patch_settings


def _candles(start: date, n: int, base: float = 100.0):
    return [{"date": (start + timedelta(days=i)).isoformat(), "open": base + i, "high": base + i + 2, "low": base + i - 1,
             "close": base + i + 1, "base_volume": 10.0, "quote_volume": 1000.0, "trade_count": 5,
             "taker_buy_quote_volume": 500.0} for i in range(n)]


def test_store_is_idempotent_and_counts_inserts(temp_db):
    rows = _candles(date(2024, 1, 1), 5)
    assert market_store.store_candles("BTC", "binance", rows) == (5, 0)
    assert market_store.store_candles("BTC", "binance", rows) == (0, 5)
    df = market_store.candles("BTC")
    assert len(df) == 5 and df["provider"].unique().tolist() == ["binance"]


def test_primary_provider_wins_and_gaps_stay_nan(temp_db, monkeypatch):
    patch_settings(monkeypatch, ohlcv_providers=("binance", "coinbase"))
    market_store.store_candles("ETH", "coinbase", _candles(date(2024, 1, 1), 6, base=200))
    b = _candles(date(2024, 1, 1), 6)
    del b[3]  # binance missing 4 Jan
    market_store.store_candles("ETH", "binance", b)
    market_store.store_candles("SOL", "binance", [c for i, c in enumerate(_candles(date(2024, 1, 1), 5)) if i != 2])
    eth = market_store.candles("ETH")
    assert eth.loc["2024-01-01", "provider"] == "binance"
    assert eth.loc["2024-01-04", "provider"] == "coinbase"   # gap filled only from a real fallback candle
    sol = market_store.candles("SOL")
    assert len(sol) == 5 and np.isnan(sol.loc["2024-01-03", "close"])  # nobody has it → stays a gap


def test_update_resumes_and_falls_back(temp_db, monkeypatch):
    patch_settings(monkeypatch, ohlcv_providers=("binance",), coins=("BTC",), backfill_start="2024-01-01")
    end = market_store.last_completed_day()
    calls = []

    def binance(symbol, start, stop):
        calls.append(("binance", start))
        if len(calls) > 1:
            raise http.ProviderError("binance returned HTTP 451")
        return _candles(start, (end - start).days + 1 - 3), 0  # leaves the last 3 days missing

    def coinbase(symbol, start, stop):
        calls.append(("coinbase", start))
        return _candles(start, (stop - start).days + 1), 0

    monkeypatch.setitem(market_store.FETCH, "binance", binance)
    monkeypatch.setitem(market_store.FETCH, "coinbase", coinbase)
    first = market_store.update_candles(trigger="test")
    # answering without the newest completed day is not success: the gap is reported
    assert first["status"] == "partial" and first["coins"]["BTC"]["status"] == "behind"
    assert calls == [("binance", date(2024, 1, 1))]

    patch_settings(monkeypatch, ohlcv_providers=("binance", "coinbase"), coins=("BTC",), backfill_start="2024-01-01")
    second = market_store.update_candles(trigger="test")
    # binance resumes from its own last day minus the overlap, fails, coinbase fills only the newer days
    last_binance = end - timedelta(days=3)
    assert calls[1] == ("binance", last_binance - timedelta(days=2))
    assert calls[2] == ("coinbase", last_binance + timedelta(days=1))
    assert second["coins"]["BTC"]["provider"] == "coinbase" and second["coins"]["BTC"]["errors"]
    df = market_store.candles("BTC")
    assert df.index.max().date() == end and df["close"].notna().all()


def test_primary_without_the_newest_day_falls_back_in_the_same_run(temp_db, monkeypatch):
    patch_settings(monkeypatch, ohlcv_providers=("binance", "coinbase"), coins=("BTC",), backfill_start="2024-01-01")
    end = market_store.last_completed_day()
    monkeypatch.setitem(market_store.FETCH, "binance", lambda s, a, b: (_candles(a, (end - a).days), 0))  # one day short
    monkeypatch.setitem(market_store.FETCH, "coinbase", lambda s, a, b: (_candles(a, (b - a).days + 1), 0))
    rep = market_store.update_candles(trigger="test")
    assert rep["status"] == "ok" and rep["coins"]["BTC"]["provider"] == "coinbase"
    df = market_store.candles("BTC")
    assert df.index.max().date() == end and df["provider"].value_counts()["coinbase"] == 1


def test_all_providers_failing_is_reported_not_hidden(temp_db, monkeypatch):
    patch_settings(monkeypatch, ohlcv_providers=("binance",), coins=("BTC",))

    def down(*_):
        raise http.ProviderError("network unreachable")

    monkeypatch.setitem(market_store.FETCH, "binance", down)
    rep = market_store.update_candles(trigger="test")
    assert rep["status"] == "error" and rep["coins"]["BTC"]["status"] == "failed"
    from app.services import jobs
    prov = {p["provider"]: p for p in jobs.providers()}
    assert prov["binance"]["consecutive_failures"] == 1 and "network unreachable" in prov["binance"]["last_error"]
    assert jobs.last_runs()[0]["last_failure"] is not None
    assert market_store.candles("BTC").empty  # nothing was invented


def test_stale_values_are_served_with_age_when_refresh_fails(temp_db, monkeypatch):
    patch_settings(monkeypatch, coins=("BTC",), stale_after_seconds=60, quote_ttl_seconds=10, snapshot_ttl_seconds=10)
    from app.db import get_conn
    with get_conn() as conn:
        conn.execute("""INSERT INTO exchange_tickers(symbol, provider, pair, quote_currency, fetched_at, last_price)
                        VALUES ('BTC','binance','BTCUSDT','USDT','2026-01-01T00:00:00Z', 50000)""")

    def down(*_a, **_k):
        raise http.ProviderError("down")

    monkeypatch.setattr(market_store.providers, "fetch_binance_tickers", down)
    monkeypatch.setattr(market_store.providers, "fetch_coinbase_tickers", down)
    monkeypatch.setattr(market_store.providers, "fetch_coingecko_markets", down)
    market_store._last_attempt.clear()
    out = market_store.coins_overview()
    price = out["coins"][0]["price"]
    assert price["value"] == 50000 and price["freshness"] == "stale" and price["age_seconds"] > 60
    assert out["refreshed"] == {"tickers": False, "snapshots": False}


@pytest.mark.parametrize("age,label", [(5, "cached"), (10_000, "stale")])
def test_freshness_labels(age, label):
    from datetime import datetime, timezone
    ts = (datetime.now(timezone.utc) - timedelta(seconds=age)).isoformat().replace("+00:00", "Z")
    assert market_store.freshness(ts)["freshness"] == label
    assert market_store.freshness(ts, refreshed_now=True)["freshness"] == "live"
    assert market_store.freshness(None)["freshness"] == "missing"
