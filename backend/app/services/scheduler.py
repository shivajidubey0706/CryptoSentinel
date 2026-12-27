"""Job definitions and an optional in-process scheduler.

Jobs (each is idempotent and safe to retry; each writes a job_runs row)
- quotes          exchange 24 h tickers            every QUOTE_TTL_SECONDS
- snapshots       CoinGecko market snapshot        every SNAPSHOT_TTL_SECONDS
- daily_refresh   new completed candles → predictions with the active models
                  → realised returns               once per UTC day after DAILY_REFRESH_UTC;
                  an incomplete run is retried every RETRY_SECONDS until it succeeds
- research        news → sentiment → 1/3-day forecasts; part of daily_refresh and
                  repeated whenever the last news is older than NEWS_TTL_SECONDS
- weekly train    retrain + re-evaluate price models and the sentiment study
                  on WEEKLY_TRAIN_WEEKDAY

How it runs
- Locally / on a always-on server: SCHEDULER_ENABLED=true starts a daemon
  thread inside the API process, or run `python scripts/pipeline.py scheduler`
  as a separate worker process.
- Serverless / sleeping free tiers: leave SCHEDULER_ENABLED off and call
  `python scripts/pipeline.py daily-refresh` from cron, Windows Task Scheduler,
  a platform cron job, or the GitHub Actions workflow in .github/workflows.

- Either way, AUTO_CATCH_UP (on by default) runs an overdue daily refresh in
  the background at start-up or when a page is viewed, so a host that slept
  through the scheduled time repairs itself.

Only one scheduler may act at a time: it holds a lease row in app_state that
it renews every loop and during long jobs, so two API workers never run the same job twice.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.db import get_conn, get_state, set_state, utc_now

log = logging.getLogger("cryptosentinel.scheduler")

LEASE_KEY = "scheduler_lease"
LEASE_SECONDS = 120
RETRY_SECONDS = 1800        # wait between attempts of a daily refresh that did not complete
TRAIN_RETRY_SECONDS = 6 * 3600
_holder = f"{socket.gethostname()}:{os.getpid()}"
_thread: threading.Thread | None = None
_stop = threading.Event()
_refreshing = 0                 # daily refreshes running in this process (any trigger)
_refreshing_guard = threading.Lock()


def refresh_running() -> bool:
    """True while a daily refresh runs here, from the first candle download to
    the last forecast. Pages use it to know that what they show may change."""
    return _refreshing > 0


def daily_refresh(trigger: str = "cli") -> dict:
    """New candles → predictions → realised returns. Safe to run repeatedly:
    candles upsert, predictions are unique per (model version, coin, horizon,
    data cutoff day). The recorded status is 'ok' only when every coin has its
    newest candle and every prediction succeeded; anything else is retried."""
    from app.services import market_store, pipeline, price_models

    global _refreshing
    day = datetime.now(timezone.utc).date().isoformat()
    status = "error"
    with _refreshing_guard:
        _refreshing += 1
    try:
        report = {"candles": market_store.update_candles(trigger=trigger, job="daily_refresh")}
        report["snapshots"] = market_store.refresh_snapshots(trigger=trigger)
        report["predictions"] = price_models.predict_all(trigger=trigger)
        status = report["candles"]["status"]
        if status == "ok" and any(v.startswith("error") for v in report["predictions"].values()):
            status = "partial"
        if settings.data_mode == "live":  # recorded as its own job; a news problem never blocks prices
            try:
                report["research"] = pipeline.refresh(trigger=trigger)
            except RuntimeError as exc:
                report["research"] = {"status": "error", "error": str(exc)}
        return report
    finally:
        set_state("last_daily_refresh", json.dumps({"at": utc_now(), "day": day, "status": status, "trigger": trigger}))
        with _refreshing_guard:
            _refreshing -= 1


def weekly_train(trigger: str = "cli") -> dict:
    from app.services import forecasting, pipeline, price_models

    try:
        report = price_models.train(trigger=trigger)
    except Exception as exc:
        set_state("last_weekly_train", json.dumps({"at": utc_now(), "version": None, "status": "error", "error": str(exc)[:300]}))
        raise
    failed = any(v["status"] == "error" for v in report["models"].values())
    set_state("last_weekly_train", json.dumps({"at": utc_now(), "version": report["version"], "status": "partial" if failed else "ok"}))
    price_models.predict_all(trigger=trigger)
    if settings.data_mode == "live" and forecasting.training_due():
        try:
            pipeline.retrain(trigger=trigger)
        except RuntimeError:  # a refresh is running; the next weekly run trains
            log.warning("research training skipped: the pipeline is busy")
    return {"version": report["version"], "models": {k: v["status"] for k, v in report["models"].items()}}


def _acquire_lease() -> bool:
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(seconds=LEASE_SECONDS)).isoformat()
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")  # read and write as one step, so two processes can't both win
        row = conn.execute("SELECT value FROM app_state WHERE key=?", (LEASE_KEY,)).fetchone()
        if row:
            lease = json.loads(row["value"])
            if lease["holder"] != _holder and lease["expires"] > now.isoformat():
                return False
        conn.execute("INSERT INTO app_state(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (LEASE_KEY, json.dumps({"holder": _holder, "expires": expires})))
    return True


@contextmanager
def _keep_lease():
    """Renews the lease while a long job runs. Training takes far longer than
    LEASE_SECONDS; without this a second worker would start the same job."""
    done = threading.Event()

    def renew():
        while not done.wait(LEASE_SECONDS / 3):
            try:
                _acquire_lease()
            except Exception:  # noqa: BLE001 — try again on the next beat
                log.exception("lease renewal failed")

    t = threading.Thread(target=renew, name="cs-lease", daemon=True)
    t.start()
    try:
        yield
    finally:
        done.set()
        t.join(timeout=5)


def _age(ts: str, now: datetime) -> float:
    return (now - datetime.fromisoformat(ts.replace("Z", "+00:00"))).total_seconds()


def _due_daily(now: datetime) -> bool:
    hh, mm = (int(x) for x in settings.daily_refresh_utc.split(":"))
    if (now.hour, now.minute) < (hh, mm):
        return False
    raw = get_state("last_daily_refresh")
    last = json.loads(raw) if raw else {}
    if last.get("day") != now.date().isoformat():
        return True
    return last.get("status", "ok") != "ok" and _age(last["at"], now) >= RETRY_SECONDS


def _due_weekly(now: datetime) -> bool:
    if settings.weekly_train_weekday < 0 or now.weekday() != settings.weekly_train_weekday:
        return False
    hh, mm = (int(x) for x in settings.daily_refresh_utc.split(":"))
    if (now.hour, now.minute) < (hh, mm):
        return False  # train after the day's candles are in
    raw = get_state("last_weekly_train")
    last = json.loads(raw) if raw else None
    if not last or last["at"][:10] != now.date().isoformat():
        return True
    return last.get("status", "ok") == "error" and _age(last["at"], now) >= TRAIN_RETRY_SECONDS


# ── Catch-up ───────────────────────────────────────────────────────────────
CATCH_UP_INTERVAL = 900  # at most one attempt per 15 min, however many pages are viewed
_last_catch_up = -1e9
_last_news = -1e9
_catch_up_guard = threading.Lock()


def lease_held_elsewhere() -> bool:
    raw = get_state(LEASE_KEY)
    lease = json.loads(raw) if raw else None
    return bool(lease and lease["holder"] != _holder and lease["expires"] > datetime.now(timezone.utc).isoformat())


def catch_up_in_background() -> bool:
    """Starts a daily refresh if the newest candle that should exist is missing,
    or a news refresh if the last one is too old, and nobody else is
    responsible for it. Never blocks the caller."""
    global _last_catch_up
    from app.services import market_store, pipeline
    from app.services.jobs import job_lock

    if not settings.auto_catch_up or settings.scheduler_enabled:
        return False  # with the scheduler on, its own loop does this
    with _catch_up_guard:
        if time.monotonic() - _last_catch_up < CATCH_UP_INTERVAL:
            return False
        behind = bool(market_store.coins_behind())
        if not (behind or pipeline.news_due()) or lease_held_elsewhere():
            return False
        lock = job_lock("api:daily_refresh")  # shared with the HTTP job: never two refreshes at once
        if not lock.acquire(blocking=False):
            return False
        _last_catch_up = time.monotonic()

    def run():
        try:
            daily_refresh(trigger="catch-up") if behind else pipeline.refresh(trigger="catch-up")
        except Exception:  # noqa: BLE001 — recorded in job_runs; retried after CATCH_UP_INTERVAL
            log.exception("catch-up refresh failed")
        finally:
            lock.release()

    threading.Thread(target=run, name="cs-catch-up", daemon=True).start()
    return True


def tick(now: datetime | None = None) -> list[str]:
    """One scheduler pass. Returns the jobs it ran (used by tests)."""
    from app.services import market_store, pipeline
    from app.services.jobs import cooldown_until

    now = now or datetime.now(timezone.utc)
    global _last_news
    ran = []
    if not _acquire_lease():
        return ran
    with get_conn() as conn:
        t = conn.execute("SELECT MAX(fetched_at) AS t FROM exchange_tickers").fetchone()["t"]
        s = conn.execute("SELECT MAX(fetched_at) AS t FROM market_snapshots").fetchone()["t"]
    if market_store._age_seconds(t) >= settings.quote_ttl_seconds:
        market_store.refresh_tickers(trigger="scheduler", max_wait=10)
        ran.append("quotes")
    if market_store._age_seconds(s) >= settings.snapshot_ttl_seconds and not cooldown_until("coingecko"):
        market_store.refresh_snapshots(trigger="scheduler", max_wait=10)
        ran.append("snapshots")
    if _due_daily(now):
        with _keep_lease():
            daily_refresh(trigger="scheduler")
        ran.append("daily_refresh")
    elif pipeline.news_due() and time.monotonic() - _last_news >= RETRY_SECONDS:
        _last_news = time.monotonic()
        with _keep_lease():
            pipeline.refresh(trigger="scheduler")
        ran.append("research_refresh")
    if _due_weekly(now):  # independent of the daily run, so a restart between the two can't skip a week
        with _keep_lease():
            weekly_train(trigger="scheduler")
        ran.append("weekly_train")
    return ran


def run_forever(interval: float = 20.0) -> None:
    log.info("scheduler started (%s)", _holder)
    while not _stop.is_set():
        try:
            tick()
        except Exception:  # noqa: BLE001 — a failed pass is logged in job_runs; keep the loop alive
            log.exception("scheduler pass failed")
        _stop.wait(interval)


def start_background() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=run_forever, name="cs-scheduler", daemon=True)
    _thread.start()


def stop_background() -> None:
    _stop.set()


def status() -> dict:
    lease = get_state(LEASE_KEY)
    last_daily = get_state("last_daily_refresh")
    last_train = get_state("last_weekly_train")
    return {
        "enabled_in_api_process": settings.scheduler_enabled,
        "auto_catch_up": settings.auto_catch_up,
        "running_here": bool(_thread and _thread.is_alive()),
        "lease": json.loads(lease) if lease else None,
        "daily_refresh_utc": settings.daily_refresh_utc,
        "weekly_train_weekday": settings.weekly_train_weekday,
        "quote_ttl_seconds": settings.quote_ttl_seconds,
        "snapshot_ttl_seconds": settings.snapshot_ttl_seconds,
        "last_daily_refresh": json.loads(last_daily) if last_daily else None,
        "last_weekly_train": json.loads(last_train) if last_train else None,
    }
