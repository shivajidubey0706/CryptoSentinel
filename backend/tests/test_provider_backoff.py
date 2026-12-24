"""A rate-limited provider is left alone for a while, and a missed connection
is repeated without using up a request."""
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.db import get_conn
from app.services import http, jobs, market_store, scheduler


def _fail(times: int, minutes_ago: float = 0, message: str = "ProviderError: rate limited by api.coingecko.com (HTTP 429)"):
    at = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with get_conn() as conn:
        conn.execute("INSERT OR REPLACE INTO provider_status(provider, last_attempt_at, last_error_at, last_error, consecutive_failures) VALUES ('coingecko',?,?,?,?)",
                     (at, at, message, times))


@pytest.fixture()
def calls(temp_db, monkeypatch):
    seen = {"snapshots": 0}
    monkeypatch.setattr(jobs, "_asked_until", {})
    monkeypatch.setattr(market_store, "_last_attempt", {"probe": 1e12, "tickers": 1e12})
    monkeypatch.setattr(market_store, "refresh_tickers", lambda **k: {"status": "ok"})
    monkeypatch.setattr(market_store, "refresh_snapshots", lambda **k: seen.__setitem__("snapshots", seen["snapshots"] + 1) or {"status": "error"})
    return seen


@pytest.mark.parametrize("times,minutes_ago,called", [
    (0, 0, 1), (1, 1, 0), (1, 6, 1), (2, 6, 0), (2, 11, 1), (9, 29, 0), (9, 31, 1)])
def test_page_views_respect_the_growing_pause(calls, times, minutes_ago, called):
    _fail(times, minutes_ago)
    market_store.ensure_fresh()
    assert calls["snapshots"] == called


def test_other_errors_do_not_pause(calls):
    _fail(3, 0, "ProviderError: api.coingecko.com returned HTTP 500")
    market_store.ensure_fresh()
    assert calls["snapshots"] == 1


def test_scheduler_and_status_page_follow_the_pause(calls, monkeypatch):
    _fail(1)
    monkeypatch.setattr(scheduler, "_due_daily", lambda now: False)
    monkeypatch.setattr(scheduler, "_due_weekly", lambda now: False)
    assert "snapshots" not in scheduler.tick()
    row = next(r for r in jobs.providers() if r["provider"] == "coingecko")
    assert row["paused_until"] and row["health"] != "healthy"  # the pause is shown, the failure is not hidden


def test_wait_requested_by_the_provider_is_honoured_and_success_ends_it(temp_db, monkeypatch):
    monkeypatch.setattr(jobs, "_asked_until", {})
    with pytest.raises(http.ProviderError), jobs.provider_call("coingecko"):
        raise http.ProviderError("rate limited by api.coingecko.com (HTTP 429)", retry_after=3600)
    left = jobs.cooldown_until("coingecko") - datetime.now(timezone.utc).timestamp()
    assert 3500 < left <= 3601
    with jobs.provider_call("coingecko"):
        pass
    assert jobs.cooldown_until("coingecko") == 0


class _Client:
    def __init__(self, *answers):
        self.answers, self.n = list(answers), 0

    def get(self, url, **_):
        self.n += 1
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def _use(monkeypatch, *answers):
    c = _Client(*answers)
    monkeypatch.setattr(http, "client", lambda: c)
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    return c


def test_missed_connection_is_repeated_but_a_refusal_is_not(monkeypatch):
    ok = httpx.Response(200, json={"articles": []})
    c = _use(monkeypatch, httpx.ConnectTimeout("x"), httpx.ConnectError("x"), ok)
    assert http.get("https://example.test/a", retries=0, connect_attempts=3) == {"articles": []} and c.n == 3
    c = _use(monkeypatch, *[httpx.ConnectTimeout("x")] * 5)
    with pytest.raises(http.ProviderError, match="ConnectTimeout"):
        http.get("https://example.test/a", retries=0, connect_attempts=3)
    assert c.n == 3
    c = _use(monkeypatch, httpx.Response(429, headers={"Retry-After": "77"}), ok)
    with pytest.raises(http.ProviderError) as e:
        http.get("https://example.test/a", retries=0, connect_attempts=3)
    assert c.n == 1 and e.value.retry_after == 77
