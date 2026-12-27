"""Follow-ups from production testing: scheduled refreshes are recognised,
CoinGecko and GDELT are left alone after HTTP 429 on every path, requests to
rate-limited hosts are spaced, and pages know a refresh is still running."""
import json
import threading
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db import get_conn, get_state, set_state
from app.services import http, jobs, market_store, scheduler, sync
from tests.conftest import patch_settings

TOKEN = "t" * 40


def _rate_limited(provider: str, minutes_ago: float = 0):
    at = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with get_conn() as conn:
        conn.execute("INSERT OR REPLACE INTO provider_status(provider, last_attempt_at, last_error_at, last_error, consecutive_failures) "
                     "VALUES (?,?,?,?,1)", (provider, at, at, f"ProviderError: rate limited by {provider} (HTTP 429)"))


@pytest.fixture()
def api(temp_db, monkeypatch, no_rate_limit):
    patch_settings(monkeypatch, job_token=TOKEN)
    ran = []
    monkeypatch.setattr(scheduler, "daily_refresh", lambda trigger="cli": ran.append(trigger) or {})
    import main

    with TestClient(main.app) as c:
        yield c, ran


# ── Scheduled refresh via the external cron ────────────────────────────────

def test_cron_call_is_recorded_and_shown_as_scheduled(api):
    c, ran = api
    status = c.get("/api/v1/data-status").json()["scheduler"]
    assert status["mode"] == "not_scheduled" and status["external_cron"]["last_at"] is None

    r = c.post("/api/v1/jobs/market-refresh", headers={"X-Job-Token": TOKEN, "X-Job-Source": "cron"})
    assert r.status_code == 200 and r.json()["trigger"] == "cron" and ran == ["cron"]
    status = c.get("/api/v1/data-status").json()["scheduler"]
    assert status["mode"] == "external_cron" and "GitHub Actions" in status["mode_note"]
    assert status["external_cron"] | {"last_at": None} == {"last_at": None, "last_result": "started", "calls": 1,
                                                           "active": True, "active_window_hours": 30}


def test_cron_call_during_a_running_refresh_counts_too(api):
    c, ran = api
    from app.services.jobs import job_lock

    lock = job_lock("api:daily_refresh")
    assert lock.acquire(blocking=False)  # e.g. the catch-up the cron's own wake-up request started
    try:
        r = c.post("/api/v1/jobs/market-refresh", headers={"X-Job-Token": TOKEN, "X-Job-Source": "cron"})
    finally:
        lock.release()
    assert r.status_code == 409 and ran == []
    cron = c.get("/api/v1/data-status").json()["scheduler"]["external_cron"]
    assert cron["last_result"] == "already_running" and cron["active"]


def test_only_token_holders_can_mark_a_call_as_scheduled(api):
    c, ran = api
    assert c.post("/api/v1/jobs/market-refresh", headers={"X-Job-Source": "cron"}).status_code == 401
    assert c.post("/api/v1/jobs/market-refresh", headers={"X-Job-Token": "x" * 40, "X-Job-Source": "cron"}).status_code == 403
    assert ran == [] and get_state("last_cron_call") is None


@pytest.mark.parametrize("source", [None, "manual", "anything-else"])
def test_other_calls_are_not_counted_as_scheduled(api, source):
    c, ran = api
    headers = {"X-Job-Token": TOKEN} | ({"X-Job-Source": source} if source else {})
    assert c.post("/api/v1/jobs/market-refresh", headers=headers).json()["trigger"] == "api"
    assert ran == ["api"] and get_state("last_cron_call") is None
    assert c.get("/api/v1/data-status").json()["scheduler"]["mode"] == "not_scheduled"


def test_an_old_cron_call_no_longer_counts(api):
    c, _ = api
    old = (datetime.now(timezone.utc) - timedelta(hours=31)).strftime("%Y-%m-%dT%H:%M:%SZ")
    set_state("last_cron_call", json.dumps({"at": old, "result": "started", "calls": 5}))
    s = c.get("/api/v1/data-status").json()["scheduler"]
    assert s["mode"] == "not_scheduled" and old in s["mode_note"] and not s["external_cron"]["active"]


def test_cron_runs_are_counted_as_scheduled_runs(api):
    c, _ = api
    with jobs.JobRun("daily_refresh", "cron"):
        pass
    with jobs.JobRun("daily_refresh", "catch-up"):
        pass
    assert c.get("/api/v1/data-status").json()["scheduler"]["scheduled_runs_recorded"] == 1


def test_cron_note_is_kept_in_permanent_storage():
    assert "last_cron_call" in sync.STATE_KEYS


# ── Pages know a refresh is running ────────────────────────────────────────

def test_research_status_reports_updating_for_the_whole_daily_refresh(temp_db, monkeypatch):
    from app.services import pipeline, price_models

    inside, release = threading.Event(), threading.Event()

    def slow_candles(**_):
        inside.set()
        release.wait(5)
        return {"status": "ok"}
    monkeypatch.setattr(market_store, "update_candles", slow_candles)
    monkeypatch.setattr(market_store, "refresh_snapshots", lambda **_: {"status": "ok"})
    monkeypatch.setattr(price_models, "predict_all", lambda **_: {})
    monkeypatch.setattr(pipeline, "refresh", lambda **_: {})
    import main

    t = threading.Thread(target=scheduler.daily_refresh, kwargs={"trigger": "catch-up"})
    t.start()
    try:
        assert inside.wait(5)
        assert not pipeline.is_running()  # the case that used to report "not updating"
        assert main.research_status()["updating"] is True
    finally:
        release.set()
        t.join(5)
    assert main.research_status()["updating"] is False


# ── CoinGecko pause on every path ──────────────────────────────────────────

def _no_calls(monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("provider must not be called while paused")
    monkeypatch.setattr(http, "get", boom)


def test_snapshots_are_not_requested_while_coingecko_is_paused(temp_db, monkeypatch):
    monkeypatch.setattr(jobs, "_asked_until", {})
    _rate_limited("coingecko")
    _no_calls(monkeypatch)
    r = market_store.refresh_snapshots(trigger="daily_refresh")
    assert r["status"] == "paused" and r["until"]
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM job_runs WHERE job='snapshots'").fetchone()["n"] == 0
        assert conn.execute("SELECT COUNT(*) AS n FROM market_snapshots").fetchone()["n"] == 0  # nothing invented


def test_live_quotes_do_not_call_while_paused_and_record_a_new_429(temp_db, monkeypatch, no_rate_limit):
    patch_settings(monkeypatch, data_mode="live")
    monkeypatch.setattr(jobs, "_asked_until", {})
    import main

    with TestClient(main.app) as c:
        def limited(*_a, **_k):
            raise http.ProviderError("rate limited by api.coingecko.com (HTTP 429)", retry_after=120)
        monkeypatch.setattr(http, "get", limited)
        first = c.get("/api/v1/market/quotes/live").json()
        assert first["available"] is False and first["quotes"] == []
        _no_calls(monkeypatch)
        second = c.get("/api/v1/market/quotes/live").json()
        assert second["available"] is False and "HTTP 429" in second["reason"] and second["quotes"] == []


def test_history_fallback_skips_paused_coingecko(temp_db, monkeypatch):
    from app.services import market_data

    patch_settings(monkeypatch, market_providers=("coingecko",), assets=("BTC",))
    monkeypatch.setattr(jobs, "_asked_until", {})
    _rate_limited("coingecko")
    _no_calls(monkeypatch)
    r = market_data.refresh_live_prices(["BTC"])
    assert r["BTC"]["ok"] is False and "paused" in r["BTC"]["errors"][0]


def test_status_page_shows_the_gdelt_pause(temp_db, monkeypatch):
    monkeypatch.setattr(jobs, "_asked_until", {})
    _rate_limited("gdelt")
    row = next(r for r in jobs.providers() if r["provider"] == "gdelt")
    assert row["paused_until"]


# ── GDELT ──────────────────────────────────────────────────────────────────

@pytest.fixture()
def gdelt(temp_db, monkeypatch):
    from app.services import news_ingestion as news

    patch_settings(monkeypatch, data_mode="live", assets=("BTC",))
    monkeypatch.setattr(news, "GDELT_MIN_INTERVAL", 0)
    monkeypatch.setattr(news, "GDELT_RETRY_WAIT", 0)
    monkeypatch.setattr(jobs, "_asked_until", {})
    sleeps = []
    monkeypatch.setattr(news.time, "sleep", lambda s: s and sleeps.append(s))  # only real waits
    return news, sleeps


def test_gdelt_is_not_asked_during_its_pause(gdelt, monkeypatch):
    news, _ = gdelt
    _rate_limited("gdelt")
    _no_calls(monkeypatch)
    with pytest.raises(http.ProviderError, match="paused after HTTP 429"):
        news.fill_news_gaps()
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM text_coverage").fetchone()["n"] == 0  # no day marked as covered


def test_gdelt_run_stops_after_repeated_rate_limits(gdelt, monkeypatch):
    news, sleeps = gdelt
    calls = []

    def limited(*_a, **_k):
        calls.append(1)
        raise http.ProviderError("rate limited by api.gdeltproject.org (HTTP 429)")
    monkeypatch.setattr(http, "get", limited)
    with pytest.raises(http.ProviderError):
        news.fill_news_gaps(max_requests=6, window_days=5)
    assert len(calls) == news.GDELT_MAX_REFUSALS < 6


def test_gdelt_long_retry_after_ends_the_run(gdelt, monkeypatch):
    news, sleeps = gdelt
    calls = []

    def limited(*_a, **_k):
        calls.append(1)
        raise http.ProviderError("rate limited by api.gdeltproject.org (HTTP 429)", retry_after=600)
    monkeypatch.setattr(http, "get", limited)
    with pytest.raises(http.ProviderError):
        news.fill_news_gaps(max_requests=6, window_days=5)
    assert len(calls) == 1 and sleeps == []
    assert jobs.cooldown_until("gdelt") > datetime.now(timezone.utc).timestamp() + 500  # its wait is kept


def test_gdelt_waits_longer_after_each_refusal(gdelt, monkeypatch):
    news, sleeps = gdelt
    monkeypatch.setattr(news, "GDELT_RETRY_WAIT", 30)
    answers = [http.ProviderError("rate limited by api.gdeltproject.org (HTTP 429)")] * 2 + [{"articles": []}] * 10

    def archive(*_a, **_k):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(http, "get", archive)
    stats = news.fill_news_gaps(max_requests=4, window_days=5)
    assert stats["refused"] == 2 and sleeps[:2] == [30, 60]


# ── Request spacing ────────────────────────────────────────────────────────

def test_requests_to_a_rate_limited_host_are_spaced(monkeypatch):
    slept = []
    monkeypatch.setattr(http, "MIN_INTERVAL", {"api.coingecko.com": 2.5})
    monkeypatch.setattr(http.time, "sleep", lambda s: slept.append(s))
    ok = httpx.Response(200, json={}, request=httpx.Request("GET", "https://api.coingecko.com/x"))

    class C:
        def get(self, *_a, **_k):
            return ok
    monkeypatch.setattr(http, "client", lambda: C())
    for _ in range(3):
        http.get("https://api.coingecko.com/api/v3/ping", retries=0)
    http.get("https://example.test/other", retries=0)
    # The clock does not move while sleep is faked, so each turn is booked one gap later.
    assert len(slept) == 2 and slept[0] == pytest.approx(2.5, abs=0.2) and slept[1] == pytest.approx(5.0, abs=0.2)
