"""Data freshness, provider health, job history and job triggers."""

from __future__ import annotations

import json
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request

from app.config import BACKEND_DIR, settings
from app.db import get_conn, get_state, set_state, utc_now
from app.deps import job_token_state, limiter, require_job_token
from app.services import jobs, market_store, scheduler, sync
from app.services.jobs import job_lock
from app.services.market_store import freshness

router = APIRouter(prefix="/api/v1", tags=["system"])


@router.get("/data-status")
def data_status():
    with get_conn() as conn:
        t = conn.execute("SELECT MAX(fetched_at) AS t FROM exchange_tickers").fetchone()["t"]
        s = conn.execute("SELECT MAX(fetched_at) AS t FROM market_snapshots").fetchone()["t"]
        c = conn.execute("SELECT MAX(date) AS d, COUNT(*) AS n FROM ohlcv_daily").fetchone()
        models = [dict(r) for r in conn.execute(
            "SELECT version, MIN(created_at) AS created_at, COUNT(*) AS n_models FROM pm_models WHERE is_active=1 GROUP BY version ORDER BY created_at DESC").fetchall()]
        preds = conn.execute("SELECT MAX(created_at) AS t, COUNT(*) AS n FROM pm_predictions").fetchone()
        sched_runs = conn.execute(
            f"SELECT COUNT(*) AS n, MAX(started_at) AS last FROM job_runs WHERE trigger IN {SCHEDULED_TRIGGERS}").fetchone()
        active = [dict(r) for r in conn.execute(
            "SELECT symbol, horizon, regressor, artifact_path, metrics_json IS NOT NULL AS evaluated, created_at FROM pm_models WHERE is_active=1").fetchall()]
        pred_days = [r["d"] for r in conn.execute(
            """SELECT (SELECT MAX(p.feature_date) FROM pm_predictions p WHERE p.version=m.version AND p.symbol=m.symbol AND p.horizon=m.horizon) AS d
               FROM pm_models m WHERE m.is_active=1""").fetchall()]
    expected_last = market_store.expected_candle_day().isoformat()
    behind = market_store.coins_behind()
    seeded = get_state("seed_restored")
    coverage = market_store.candle_coverage()
    for row in coverage:  # gaps are reported, never filled
        span = (date.fromisoformat(row["last"]) - date.fromisoformat(row["first"])).days + 1
        row["missing_days"] = span - row["n"]
    sched = scheduler.status()
    lease_holder = (sched.get("lease") or {}).get("holder")
    lease_fresh = bool(sched.get("lease")) and sched["lease"].get("expires", "") > utc_now()
    cron = external_cron()
    sched["external_cron"] = cron
    sched["mode"] = ("in_api_process" if sched["running_here"] else "external_worker" if lease_fresh
                     else "external_cron" if cron["active"] else "not_scheduled")
    sched["mode_note"] = {
        "in_api_process": "The scheduler thread runs inside this API process.",
        "external_worker": f"A separate scheduler worker holds the lease ({lease_holder}).",
        "external_cron": "No scheduler thread runs on this server: an external cron (the GitHub Actions daily-refresh "
                         f"workflow) calls the protected job endpoint. Last call {cron['last_at']} ({cron['last_result']}).",
        "not_scheduled": "No scheduler runs on this server"
                         + (f", and the external cron has not called in {CRON_ACTIVE_HOURS} hours"
                            f" (last call {cron['last_at']})" if cron["last_at"] else "")
                         + ". "
                         + ("An overdue daily refresh starts when a page is viewed or an external cron calls the job endpoint; "
                            if settings.auto_catch_up else "Daily candles and predictions only update when someone runs the job; ")
                         + "retraining is started separately.",
    }[sched["mode"]]
    sched["scheduled_runs_recorded"] = sched_runs["n"]
    sched["last_scheduled_run_at"] = sched_runs["last"]
    root = BACKEND_DIR
    model_status = {
        "active": len(active), "evaluated": sum(1 for a in active if a["evaluated"]),
        "artefacts_present": sum(1 for a in active if a["artifact_path"] and (root / a["artifact_path"]).is_file()),
        "baseline_selected": sum(1 for a in active if a["regressor"] in {"zero", "hist_mean"}),
        "predictions_current": sum(1 for d in pred_days if d and d >= expected_last),
        "trained_at": max((a["created_at"] for a in active), default=None),
    }
    return {
        "now_note": "All times are UTC.",
        "tickers": freshness(t) | {"ttl_seconds": settings.quote_ttl_seconds},
        "snapshots": freshness(s) | {"ttl_seconds": settings.snapshot_ttl_seconds},
        "candles": {"latest_day": c["d"], "rows": c["n"], "expected_latest_day": expected_last,
                    "up_to_date": not behind, "coins_behind": behind,
                    "coverage": coverage, "missing_days_total": sum(r["missing_days"] for r in coverage)},
        "providers": jobs.providers(),
        "jobs": jobs.last_runs(),
        "recent_runs": jobs.recent_runs(25),
        "scheduler": sched,
        "price_models": {"active_versions": models, "latest_prediction_at": preds["t"], "predictions_stored": preds["n"], "status": model_status},
        "storage": {"database_created_at": get_state("database_created_at"), "seed": json.loads(seeded) if seeded else None,
                    "permanent": sync.status()},
        "jobs_protected": True,  # fail closed: either a token is required or the endpoints are disabled
        "job_endpoints": {"state": "protected" if job_token_state() == "configured" else "disabled",
                          "detail": "X-Job-Token required (constant-time check); 6/h refresh, 2/h training per IP; one run at a time"
                          if job_token_state() == "configured" else
                          "JOB_TOKEN not configured, so every HTTP job request is refused; jobs run only via the CLI or the scheduler"},
        "coins": list(settings.coins),
    }


# Triggers that mean "nobody had to look at a page": the in-process scheduler
# and an external cron calling the protected job endpoint.
SCHEDULED_TRIGGERS = ("scheduler", "cron")
CRON_STATE = "last_cron_call"
CRON_ACTIVE_HOURS = 30  # three calls a day are planned; one missed day still counts as scheduled
JOB_SOURCES = {"cron": "cron", "manual": "api"}  # X-Job-Source value -> recorded trigger; anything else is "api"


def external_cron() -> dict:
    """The last call of the external cron, as recorded by the job endpoint.
    Only a caller holding JOB_TOKEN can produce one, so it cannot be faked
    from a browser. Saved to permanent storage with the other schedule notes."""
    raw = get_state(CRON_STATE)
    info = json.loads(raw) if raw else {}
    last = info.get("at")
    age_h = None
    if last:
        from datetime import datetime, timezone
        age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds() / 3600
    return {"last_at": last, "last_result": info.get("result"), "calls": info.get("calls", 0),
            "active": age_h is not None and age_h <= CRON_ACTIVE_HOURS, "active_window_hours": CRON_ACTIVE_HOURS}


def _note_cron(result: str) -> None:
    raw = get_state(CRON_STATE)
    calls = (json.loads(raw).get("calls", 0) if raw else 0) + 1
    set_state(CRON_STATE, json.dumps({"at": utc_now(), "result": result, "calls": calls}))


def _start(background: BackgroundTasks, name: str, fn, trigger: str = "api") -> dict:
    """Acquired atomically here (not inside the task), so two requests can
    never both start the same job; released when the job finishes or fails.
    A cron call that finds the job already running (typically the start-up
    catch-up, which the cron's own wake-up request set off) is recorded too:
    the refresh it asked for is happening."""
    lock = job_lock(f"api:{name}")
    if not lock.acquire(blocking=False):
        if trigger == "cron":
            _note_cron("already_running")
        raise HTTPException(409, f"'{name}' is already running.")

    def run():
        try:
            fn(trigger=trigger)
        finally:
            lock.release()

    try:
        background.add_task(run)
    except Exception:
        lock.release()
        raise
    if trigger == "cron":
        _note_cron("started")
    return {"started": True, "job": name, "trigger": trigger}


@router.post("/jobs/market-refresh", dependencies=[Depends(require_job_token)])
@limiter.limit("6/hour")
def job_market_refresh(request: Request, background: BackgroundTasks, x_job_source: str | None = Header(None)):
    """New candles, market snapshot, predictions with the active models.
    `X-Job-Source: cron` marks a call from the scheduled workflow; it is only
    read after the token check has passed."""
    return _start(background, "daily_refresh", scheduler.daily_refresh, JOB_SOURCES.get((x_job_source or "").lower(), "api"))


@router.post("/jobs/train-price-models", dependencies=[Depends(require_job_token)])
@limiter.limit("2/hour")
def job_train_price_models(request: Request, background: BackgroundTasks):
    """Retrain and re-evaluate every price model (takes several minutes)."""
    return _start(background, "train_price_models", scheduler.weekly_train)
