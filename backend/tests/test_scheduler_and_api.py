"""Scheduler idempotency and leasing, plus the market / prediction / status
endpoints on a temporary database with no network access."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.services import http, market_store, scheduler
from tests.conftest import patch_settings
from tests.test_price_models import _frame, _store


@pytest.fixture()
def offline(monkeypatch):
    def down(*_a, **_k):
        raise http.ProviderError("offline in tests")

    for name in ("fetch_binance_tickers", "fetch_coinbase_tickers", "fetch_coingecko_markets"):
        monkeypatch.setattr(market_store.providers, name, down)
    market_store._last_attempt.clear()


def test_daily_job_runs_once_per_day(temp_db, monkeypatch, offline):
    patch_settings(monkeypatch, daily_refresh_utc="00:15", weekly_train_weekday=-1)
    calls = []
    monkeypatch.setattr(scheduler, "daily_refresh", lambda trigger: (calls.append(trigger),
                        scheduler.set_state("last_daily_refresh", '{"day": "2026-10-24"}')))
    early = datetime(2026, 10, 24, 0, 5, tzinfo=timezone.utc)
    late = datetime(2026, 10, 24, 6, 0, tzinfo=timezone.utc)
    assert "daily_refresh" not in scheduler.tick(early)
    assert "daily_refresh" in scheduler.tick(late)
    assert "daily_refresh" not in scheduler.tick(late)   # already done today
    assert calls == ["scheduler"]


def test_lease_blocks_a_second_scheduler(temp_db, monkeypatch, offline):
    import json
    from datetime import timedelta
    future = (datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat()
    scheduler.set_state(scheduler.LEASE_KEY, json.dumps({"holder": "other-host:1", "expires": future}))
    assert scheduler.tick() == []


@pytest.fixture()
def api(temp_db, monkeypatch, offline, no_rate_limit, tmp_path):
    from app.services import price_models as pm
    patch_settings(monkeypatch, coins=("BTC", "ETH"), pm_horizons=(1,), pm_min_train_days=250, pm_test_days=120,
                   pm_refit_every=60, ohlcv_providers=("binance",))
    monkeypatch.setattr(pm, "ARTIFACT_DIR", tmp_path / "models" / "price")
    monkeypatch.setattr(pm, "BACKEND_DIR", tmp_path)
    _store("BTC", _frame(900, 1))
    _store("ETH", _frame(900, 2))
    import main

    with TestClient(main.app) as c:
        yield c


def test_market_endpoints_without_snapshots(api):
    r = api.get("/api/v1/market/coins", params={"sort": "name"})
    assert r.status_code == 200 and [c["symbol"] for c in r.json()["coins"]] == ["BTC", "ETH"]
    assert r.json()["coins"][0]["price"] is None   # provider offline and nothing stored: no invented price
    d = api.get("/api/v1/market/coins/ETH").json()
    assert d["risk"]["available"] and d["summary"]["available"] and "beta_to_btc" in d["risk"]
    h = api.get("/api/v1/market/coins/ETH/history", params={"start": "2023-01-01", "end": "2023-01-31", "limit": 10}).json()
    assert h["total"] == 31 and len(h["rows"]) == 10 and h["rows"][0]["date"] == "2023-01-01"
    assert h["rows"][0]["sma_20"] is not None   # computed before slicing
    assert api.get("/api/v1/market/coins/SOL").status_code == 404  # not in the configured universe
    assert api.get("/api/v1/market/coins/ETH/history", params={"start": "2023-02-01", "end": "2023-01-01"}).status_code == 422


def test_predictions_before_and_after_training(api):
    from app.services import price_models as pm
    r = api.get("/api/v1/predictions/ETH").json()
    assert r["horizons"]["1"]["available"] is False
    pm.train(trigger="test")
    r = api.get("/api/v1/predictions/ETH").json()["horizons"]["1"]
    assert r["available"] and r["forecast"]["feature_date"] == market_store.candles("ETH").index.max().strftime("%Y-%m-%d")
    assert r["signal"]["status"] in {"no_supported_signal", "research_signal"} and set(r["signal"]["checks"]) == {
        "beats_no_change_on_validation", "significant_on_test", "backtest_beats_buy_and_hold_on_test",
        "backtest_beats_cash_on_test"}
    # repeated requests do not create duplicate predictions
    api.get("/api/v1/predictions/ETH")
    assert len([h for h in api.get("/api/v1/predictions/ETH").json()["horizons"]["1"]["history"]]) == 1
    perf = api.get("/api/v1/price-models").json()["models"]
    assert {m["symbol"] for m in perf} == {"BTC", "ETH"} and all(m["rmse"]["test"]["zero"] for m in perf)
    oos = api.get("/api/v1/price-models/ETH/oos", params={"segment": "test"}).json()
    assert oos["rows"] and all(row["segment"] == "test" for row in oos["rows"])


def test_signal_requires_all_evidence():
    from app.routers.predictions import signal
    weak = {"beats_zero_on_validation": True, "dm_best_ml_vs_zero_test": {"p_value": 0.4, "stat": -0.5}, "backtest": None}
    assert signal(weak, 0.01)["status"] == "no_supported_signal"
    strong = {"dm_best_ml_vs_zero_validation": {"p_value": 0.01, "stat": -2.5}, "dm_best_ml_vs_zero_test": {"p_value": 0.01, "stat": -2.5},
              "backtest": {"test": {"strategy": {"sharpe": 1.2, "total_return": 0.3}, "buy_and_hold": {"sharpe": 0.5, "total_return": 0.1}}}}
    s = signal(strong, 0.01)
    assert s["status"] == "research_signal" and s["stance"] == "model_favours_holding"
    assert "buy" not in s["stance"]


def test_data_status_and_ready(api):
    api.get("/api/v1/market/coins")  # provider calls fail offline; the failures must be recorded
    s = api.get("/api/v1/data-status").json()
    assert s["candles"]["rows"] > 0 and s["jobs_protected"] is True and s["job_endpoints"]["state"] == "disabled"
    assert s["scheduler"]["mode"] == "not_scheduled" and s["candles"]["missing_days_total"] == 0
    assert s["price_models"]["status"]["active"] == 0
    assert {p["provider"] for p in s["providers"]} >= {"binance", "coingecko"}  # failed attempts were recorded
    assert api.get("/api/v1/ready").status_code == 200
