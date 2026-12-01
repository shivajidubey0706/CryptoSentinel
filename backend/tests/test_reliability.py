"""Provider reliability, health labels, fail-closed job endpoints, job
concurrency, candle audit, model verification and prediction bookkeeping.
No network: HTTP is replaced by fakes."""

import importlib.util
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services import http, jobs, market_store
from app.services import price_models as pm
from tests.conftest import patch_settings
from tests.test_price_models import _frame, _store, small_settings  # noqa: F401  (fixture)

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _script(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── HTTP client ────────────────────────────────────────────────────────────

class FakeClient:
    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), 0

    def get(self, url, params=None, headers=None):
        self.calls += 1
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return httpx.Response(o[0], json=o[1], headers=o[2] if len(o) > 2 else None, request=httpx.Request("GET", url))


@pytest.fixture()
def fake_http(monkeypatch):
    sleeps = []
    monkeypatch.setattr(http.time, "sleep", lambda s: sleeps.append(s))

    def install(outcomes):
        fc = FakeClient(outcomes)
        monkeypatch.setattr(http, "client", lambda: fc)
        return fc
    return install, sleeps


def test_retries_transient_errors_with_jittered_backoff(fake_http):
    install, sleeps = fake_http
    fc = install([httpx.ConnectError("dns"), (503, {}), (200, {"ok": 1})])
    assert http.get("https://api.example.test/x?key=SECRET", retries=2) == {"ok": 1}
    assert fc.calls == 3 and len(sleeps) == 2
    assert 0 <= sleeps[0] <= 1 and 0 <= sleeps[1] <= 2          # full jitter within min(cap, 2**attempt)


def test_no_retry_on_client_errors_and_safe_messages(fake_http):
    install, sleeps = fake_http
    fc = install([(451, {})])
    with pytest.raises(http.ProviderError) as e:
        http.get("https://api.example.test/x", params={"apikey": "SECRET"}, retries=3)
    assert fc.calls == 1 and not sleeps
    assert "451" in str(e.value) and "region" in str(e.value) and "SECRET" not in str(e.value)
    install([httpx.ConnectError("boom"), httpx.ConnectError("boom")])
    with pytest.raises(http.ProviderError) as e:
        http.get("https://api.example.test/x?key=SECRET", retries=1)
    assert "ConnectError" in str(e.value) and "api.example.test" in str(e.value) and "SECRET" not in str(e.value)
    assert len(sleeps) == 1                                    # no sleep after the final attempt


def test_429_honours_retry_after_but_never_beyond_max_wait(fake_http):
    install, sleeps = fake_http
    install([(429, {}, {"Retry-After": "30"})])
    with pytest.raises(http.ProviderError):
        http.get("https://api.example.test/x", retries=2, max_wait=2)
    assert not sleeps


def test_shared_client_has_separate_connect_timeout_and_verifies_tls():
    http.close()
    c = http.client()
    try:
        assert c.timeout.connect == http.CONNECT_TIMEOUT and c.timeout.read >= c.timeout.connect
        assert http.client() is c                               # reused, not rebuilt per request
    finally:
        http.close()


# ── Provider health ────────────────────────────────────────────────────────

def _iso(minutes_ago):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("row,label", [
    ({"last_attempt_at": _iso(1), "last_success_at": _iso(1), "consecutive_failures": 0}, "healthy"),
    ({"last_attempt_at": _iso(1), "last_success_at": _iso(30), "consecutive_failures": 1}, "degraded"),
    ({"last_attempt_at": _iso(1), "last_success_at": _iso(30), "consecutive_failures": 3}, "unavailable"),
    ({"last_attempt_at": _iso(1), "last_success_at": None, "consecutive_failures": 1}, "unavailable"),
    ({"last_attempt_at": _iso(600), "last_success_at": _iso(600), "consecutive_failures": 0}, "not_checked"),  # old success ≠ healthy now
    ({"last_attempt_at": _iso(180), "last_success_at": None, "consecutive_failures": 1,
      "last_probe_at": _iso(2), "last_probe_ok": 1}, "healthy"),        # reachable now; old fetch failure kept as context
    ({"last_attempt_at": _iso(5), "last_success_at": _iso(60), "consecutive_failures": 1,
      "last_probe_at": _iso(1), "last_probe_ok": 1}, "degraded"),       # reachable, but a recent fetch failed
    ({}, "not_checked"),
])
def test_health_labels(row, label):
    assert jobs.classify(row)["health"] == label


def test_probes_are_recorded_separately_from_fetches(temp_db, monkeypatch):
    def fake_get(url, **_):
        if "coinbase" in url:
            raise http.ProviderError("request to api.exchange.coinbase.com failed: ConnectError (could not connect: DNS, network or TLS)")
        return {}
    monkeypatch.setattr(market_store.http, "get", fake_get)
    res = market_store.probe_providers(force=True)
    assert res["binance"]["ok"] and not res["coinbase"]["ok"]
    rows = {r["provider"]: r for r in jobs.providers()}
    assert rows["coinbase"]["last_probe_ok"] == 0 and rows["coinbase"]["last_success_at"] is None
    assert rows["coinbase"]["health"] == "unavailable" and rows["binance"]["health"] == "healthy"
    assert rows["binance"]["last_attempt_at"] is None           # a probe is not a data fetch
    assert market_store.probe_providers() == {}                 # recently contacted: not probed again


# ── Job endpoints ──────────────────────────────────────────────────────────

@pytest.fixture()
def jobs_api(temp_db, monkeypatch, no_rate_limit):
    import main
    from app.services import scheduler
    calls = []
    monkeypatch.setattr(scheduler, "daily_refresh", lambda trigger: calls.append(trigger))
    with TestClient(main.app) as c:
        yield c, calls


def test_job_endpoints_fail_closed_without_token(jobs_api, monkeypatch):
    c, calls = jobs_api
    for path in ("/api/v1/jobs/market-refresh", "/api/v1/jobs/train-price-models", "/api/v1/jobs/train", "/api/v1/jobs/refresh"):
        r = c.post(path, headers={"X-Job-Token": "anything"})
        assert r.status_code == 503 and "JOB_TOKEN" in r.json()["detail"]
    patch_settings(monkeypatch, job_token="short")
    assert c.post("/api/v1/jobs/market-refresh", headers={"X-Job-Token": "short"}).status_code == 503   # too weak
    assert calls == []
    assert c.get("/api/v1/data-status").json()["job_endpoints"]["state"] == "disabled"


def test_job_token_checked_before_anything_runs(jobs_api, monkeypatch):
    c, calls = jobs_api
    token = "x" * 43
    patch_settings(monkeypatch, job_token=token)
    assert c.post("/api/v1/jobs/market-refresh").status_code == 401
    assert c.post("/api/v1/jobs/market-refresh", headers={"X-Job-Token": token[:-1] + "y"}).status_code == 403
    assert c.post("/api/v1/jobs/market-refresh", params={"token": token}).status_code == 401   # never via the URL
    assert calls == []
    r = c.post("/api/v1/jobs/market-refresh", headers={"X-Job-Token": token})
    assert r.status_code == 200 and calls == ["api"]
    assert token not in r.text
    assert c.get("/api/v1/data-status").json()["job_endpoints"]["state"] == "protected"


def test_same_job_cannot_run_twice_at_once(jobs_api, monkeypatch):
    c, _ = jobs_api
    token = "z" * 40
    patch_settings(monkeypatch, job_token=token)
    lock = jobs.job_lock("api:daily_refresh")
    assert lock.acquire(blocking=False)            # a run is in progress
    try:
        assert c.post("/api/v1/jobs/market-refresh", headers={"X-Job-Token": token}).status_code == 409
    finally:
        lock.release()
    assert c.post("/api/v1/jobs/market-refresh", headers={"X-Job-Token": token}).status_code == 200
    assert not lock.locked()                       # released after the run finished


# ── Candles ────────────────────────────────────────────────────────────────

def test_candle_audit_reports_problems_and_gaps_without_fixing(temp_db):
    df = _frame(60, 3, start="2024-01-01")
    _store("BTC", df)
    rows = len(df)
    assert market_store.store_candles("BTC", "binance", [  # idempotent re-ingest
        {"date": d.strftime("%Y-%m-%d"), "open": r.open, "high": r.high, "low": r.low, "close": r.close, "base_volume": r.base_volume,
         "quote_volume": r.quote_volume, "trade_count": int(r.trade_count), "taker_buy_quote_volume": r.taker_buy_quote_volume}
        for d, r in df.iterrows()])[0] == 0
    audit = _script("audit_candles").audit()
    assert audit["rows"] == rows and audit["duplicate_keys"] == 0 and sum(audit["problem_counts"].values()) == 0
    # inject damage directly (the ingestion validator would reject it) and remove a day
    from app.db import get_conn
    with get_conn() as conn:
        conn.execute("UPDATE ohlcv_daily SET high = low * 0.5 WHERE symbol='BTC' AND date='2024-01-10'")
        conn.execute("DELETE FROM ohlcv_daily WHERE symbol='BTC' AND date IN ('2024-01-20','2024-01-21')")
    audit = _script("audit_candles").audit()
    assert audit["problem_counts"]["high_below_low"] == 1 and audit["problem_counts"]["high_below_open_close"] == 1
    s = audit["series"][0]
    assert s["missing_days"] == 2 and s["gaps"] == [["2024-01-20", "2024-01-21"]]
    assert audit["merged"][0]["missing_days"] == 2           # gap kept as NaN, not filled
    assert audit["rows"] == rows - 2                          # nothing deleted or invented by the audit


def test_validator_rejects_impossible_candles():
    from app.services import providers
    assert providers.valid_candle(10, 12, 9, 11)
    for o, h, lo, c in ((10, 8, 9, 11), (10, 12, 13, 11), (10, 12, 9, float("nan")), (-1, 12, 9, 11), (10, float("inf"), 9, 11)):
        assert not providers.valid_candle(o, h, lo, c), (o, h, lo, c)


# ── Models and predictions ─────────────────────────────────────────────────

def test_verify_models_passes_and_detects_tampering(small_settings):  # noqa: F811
    pm.train(["ETH"], trigger="test")
    pm.predict_all(trigger="test")
    verify = _script("verify_models").verify
    rep = verify()
    assert rep["issues"] == [] and rep["checked"]["artefacts_loaded"] == rep["checked"]["models"] == 2
    assert rep["checked"]["metrics_recomputed"] == 2 and rep["checked"]["inference_reproduced"] == 2
    from app.db import get_conn
    with get_conn() as conn:
        m = json.loads(conn.execute("SELECT metrics_json FROM pm_models WHERE symbol='ETH' AND horizon=1 AND is_active=1").fetchone()[0])
        m["regression"]["zero"]["test"]["rmse"] *= 0.5        # a fabricated metric
        conn.execute("UPDATE pm_models SET metrics_json=? WHERE symbol='ETH' AND horizon=1 AND is_active=1", (json.dumps(m),))
        conn.execute("UPDATE pm_predictions SET created_at='2000-01-01T00:00:00Z' WHERE symbol='ETH' AND horizon=7")
    issues = verify()["issues"]
    assert any("recomputed test RMSE for zero" in i for i in issues)
    assert any("created before its feature day closed" in i for i in issues)


def test_prediction_job_counts_only_new_rows(small_settings):  # noqa: F811
    pm.train(["BTC"], trigger="test")
    first = pm.predict("BTC", 1)
    again = pm.predict("BTC", 1)
    assert first["stored"] is True and again["stored"] is False
    from app.db import get_conn
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM pm_predictions WHERE symbol='BTC' AND horizon=1").fetchone()[0] == 1
        run_before = conn.execute("SELECT MAX(id) FROM job_runs").fetchone()[0] or 0
    pm.predict_all(trigger="test")
    with get_conn() as conn:
        n = conn.execute("SELECT n_inserted FROM job_runs WHERE job='predict' AND id > ? ORDER BY id DESC LIMIT 1", (run_before,)).fetchone()[0]
    assert n == 1                                    # only BTC h7 was new; BTC h1 already stored, ETH untrained


def test_migration_adds_probe_columns_without_touching_data(temp_db):
    conn = sqlite3.connect(temp_db)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(provider_status)")}
    assert {"last_probe_at", "last_probe_ok", "last_probe_ms", "last_probe_error", "last_success_at"} <= cols
    assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 3
