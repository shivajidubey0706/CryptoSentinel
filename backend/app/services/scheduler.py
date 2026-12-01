"""Job definitions and an optional in-process scheduler.

Jobs (each is idempotent and safe to retry; each writes a job_runs row)
- quotes          exchange 24 h tickers            every QUOTE_TTL_SECONDS
- snapshots       CoinGecko market snapshot        every SNAPSHOT_TTL_SECONDS
- daily_refresh   new completed candles → predictions with the active models
                  → realised returns               once per UTC day after DAILY_REFRESH_UTC
- weekly train    retrain + re-evaluate price models on WEEKLY_TRAIN_WEEKDAY

How it runs
- Locally / on a always-on server: SCHEDULER_ENABLED=true starts a daemon
  thread inside the API process, or run `python scripts/pipeline.py scheduler`
  as a separate worker process.
- Serverless / sleeping free tiers: leave SCHEDULER_ENABLED off and call
  `python scripts/pipeline.py daily-refresh` from cron, Windows Task Scheduler,
  a platform cron job, or the GitHub Actions workflow in .github/workflows.

Only one scheduler may act at a time: it holds a lease row in app_state that
it renews every loop, so two API workers never run the same job twice.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.db import get_conn, get_state, set_state, utc_now

log = logging.getLogger("cryptosentinel.scheduler")

LEASE_KEY = "scheduler_lease"
LEASE_SECONDS = 120
_holder = f"{socket.gethostname()}:{os.getpid()}"
_thread: threading.Thread | None = None
_stop = threading.Event()


def daily_refresh(trigger: str = "cli") -> dict:
    """New candles → predictions → realised returns. Safe to run repeatedly:
    candles upsert, predictions are unique per (model version, coin, horizon,
    data cutoff day)."""
    from app.services import market_store, price_models

    report = {"candles": market_store.update_candles(trigger=trigger, job="daily_refresh")}
    report["snapshots"] = market_store.refresh_snapshots(trigger=trigger)
    report["predictions"] = price_models.predict_all(trigger=trigger)
    set_state("last_daily_refresh", json.dumps({"at": utc_now(), "day": datetime.now(timezone.utc).date().isoformat(),
                                                "status": report["candles"]["status"]}))
    return report


def weekly_train(trigger: str = "cli") -> dict:
    from app.services import price_models

    report = price_models.train(trigger=trigger)
    set_state("last_weekly_train", json.dumps({"at": utc_now(), "version": report["version"]}))
    price_models.predict_all(trigger=trigger)
    return {"version": report["version"], "models": {k: v["status"] for k, v in report["models"].items()}}


def _acquire_lease() -> bool:
    now = datetime.now(timezone.utc)
    expires = (now + timedelta(seconds=LEASE_SECONDS)).isoformat()
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM app_state WHERE key=?", (LEASE_KEY,)).fetchone()
        if row:
            lease = json.loads(row["value"])
            if lease["holder"] != _holder and lease["expires"] > now.isoformat():
                return False
        conn.execute("INSERT INTO app_state(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (LEASE_KEY, json.dumps({"holder": _holder, "expires": expires})))
    return True


def _due_daily(now: datetime) -> bool:
    hh, mm = (int(x) for x in settings.daily_refresh_utc.split(":"))
    if (now.hour, now.minute) < (hh, mm):
        return False
    last = get_state("last_daily_refresh")
    return not last or json.loads(last).get("day") != now.date().isoformat()


def _due_weekly(now: datetime) -> bool:
    if settings.weekly_train_weekday < 0 or now.weekday() != settings.weekly_train_weekday:
        return False
    last = get_state("last_weekly_train")
    return not last or json.loads(last)["at"][:10] != now.date().isoformat()


def tick(now: datetime | None = None) -> list[str]:
    """One scheduler pass. Returns the jobs it ran (used by tests)."""
    from app.services import market_store

    now = now or datetime.now(timezone.utc)
    ran = []
    if not _acquire_lease():
        return ran
    with get_conn() as conn:
        t = conn.execute("SELECT MAX(fetched_at) AS t FROM exchange_tickers").fetchone()["t"]
        s = conn.execute("SELECT MAX(fetched_at) AS t FROM market_snapshots").fetchone()["t"]
    if market_store._age_seconds(t) >= settings.quote_ttl_seconds:
        market_store.refresh_tickers(trigger="scheduler", max_wait=10)
        ran.append("quotes")
    if market_store._age_seconds(s) >= settings.snapshot_ttl_seconds:
        market_store.refresh_snapshots(trigger="scheduler", max_wait=10)
        ran.append("snapshots")
    if _due_daily(now):
        daily_refresh(trigger="scheduler")
        ran.append("daily_refresh")
        if _due_weekly(now):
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
        "running_here": bool(_thread and _thread.is_alive()),
        "lease": json.loads(lease) if lease else None,
        "daily_refresh_utc": settings.daily_refresh_utc,
        "weekly_train_weekday": settings.weekly_train_weekday,
        "quote_ttl_seconds": settings.quote_ttl_seconds,
        "snapshot_ttl_seconds": settings.snapshot_ttl_seconds,
        "last_daily_refresh": json.loads(last_daily) if last_daily else None,
        "last_weekly_train": json.loads(last_train) if last_train else None,
    }
