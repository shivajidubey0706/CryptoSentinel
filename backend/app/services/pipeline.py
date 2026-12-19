"""End-to-end pipeline: ingest → score → aggregate → train/evaluate → forecast.

`refresh` is the automatic part (new prices, news, scores, forecasts);
`retrain` runs weekly. Both write a job_runs row and are safe to repeat.

Used by the CLI (scripts/pipeline.py) and the API's background jobs. A single
process-wide lock prevents overlapping runs (duplicate ingestion, two
trainings writing at once)."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime

from app.coins import COIN_REGISTRY
from app.config import settings
from app.db import get_conn, get_state, init_db, set_state, utc_now
from app.services import aggregation, forecasting, market_data, news_ingestion, sentiment
from app.services.jobs import JobRun

log = logging.getLogger("cryptosentinel.pipeline")
_lock = threading.Lock()

STEPS = ("load-sample", "refresh-live", "train-text-model", "evaluate-engines", "score", "aggregate", "train", "realize")
REFRESH_STEPS = ("refresh-live", "score", "aggregate", "forecast", "realize")


def is_running() -> bool:
    return _lock.locked()


def run(steps: list[str] | None = None, live: bool | None = None, engine: str | None = None) -> dict:
    if not _lock.acquire(blocking=False):
        raise RuntimeError("the pipeline is already running")
    started = time.time()
    steps = steps or list(STEPS)
    live = settings.data_mode == "live" if live is None else live
    report: dict = {"started_at": utc_now(), "steps": {}, "live": live}
    set_state("pipeline_status", json.dumps({"running": True, "started_at": report["started_at"], "steps": steps}))
    try:
        init_db()
        if "load-sample" in steps:
            report["steps"]["load-sample"] = {
                "prices_upserted": market_data.load_sample_prices(),
                "text": news_ingestion.load_sample_news(),
            }
        if "refresh-live" in steps and live:
            report["steps"]["refresh-live"] = {"market": _refresh_prices(), "text": news_ingestion.refresh_live_text()}
        if "train-text-model" in steps:
            report["steps"]["train-text-model"] = sentiment.train_crypto_lr()
        if "evaluate-engines" in steps:
            report["steps"]["evaluate-engines"] = sentiment.evaluate_engines()
        chosen = engine or sentiment.active_engine()
        report["engine"] = chosen
        if "score" in steps:
            report["steps"]["score"] = {"scored": sentiment.score_pending(chosen)}
        if "aggregate" in steps:
            report["steps"]["aggregate"] = {"rows": aggregation.aggregate(chosen)}
        if "train" in steps:
            report["steps"]["train"] = forecasting.train_and_forecast(chosen)
        if "forecast" in steps:
            report["steps"]["forecast"] = forecasting.forecast_latest(chosen)
        if "realize" in steps:
            report["steps"]["realize"] = {"updated": forecasting.update_realized_returns()}
        report["status"] = "completed"
    except Exception as exc:
        log.exception("pipeline failed")
        report["status"] = "failed"
        report["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        report["finished_at"] = utc_now()
        report["seconds"] = round(time.time() - started, 1)
        set_state("pipeline_status", json.dumps({"running": False, "last": _brief(report)}, default=str))
        _lock.release()
    return report


def _refresh_prices() -> dict:
    """Exchange candles (Binance, then Coinbase). Only an asset that both miss
    gets its daily close from CoinGecko."""
    from app.services import market_store

    coins = [s for s in settings.assets if s in COIN_REGISTRY]
    out = {"candles": market_store.update_candles(coins, trigger="research", job="research_candles")["status"]}
    expected = market_store.expected_candle_day().isoformat()
    last = market_store.last_candles()
    missing = [s for s in settings.assets if last.get(s, {"date": ""})["date"] < expected]
    if missing:
        out["fallback"] = market_data.refresh_live_prices(missing)
    return out


def refresh(trigger: str = "cli") -> dict:
    """New prices and news → scores → daily sentiment → 1/3-day forecasts.
    'ok' only when every source answered, 'partial' when some did, 'error'
    when no news source did or a step failed. Raises if already running."""
    with JobRun("research_refresh", trigger) as job:
        report = run(list(REFRESH_STEPS), live=True)
        if report["status"] != "completed":
            job.status, job.error = "error", report.get("error")
            return {"status": job.status, "error": job.error}
        news = report["steps"]["refresh-live"]["text"]
        forecasts = report["steps"]["forecast"]
        failed = [f"{k}: {v['error']}" for k, v in news.items() if not v["ok"]]
        failed += [f"forecast {k}: {v}" for k, v in forecasts.items() if v.startswith(("error", "skipped"))]
        job.n_inserted = sum(v.get("inserted", 0) for v in news.values())
        job.details = {"news": news, "market": report["steps"]["refresh-live"]["market"], "forecasts": forecasts}
        if failed:
            job.status = "partial" if any(v["ok"] for v in news.values()) else "error"
            job.error = "; ".join(failed)[:500]
        return {"status": job.status, "new_texts": job.n_inserted, "error": job.error, "forecasts": forecasts}


def retrain(trigger: str = "cli") -> dict:
    """Full walk-forward evaluation of the study on all stored data."""
    with JobRun("research_train", trigger) as job:
        report = run(["score", "aggregate", "train", "realize"], live=False)
        job.details = {"assets": report["steps"].get("train", {}).get("assets", {})}
        if report["status"] != "completed":
            job.status, job.error = "error", report.get("error")
        return {"status": job.status, "error": job.error, "run_id": report["steps"].get("train", {}).get("run_id")}


def news_due() -> bool:
    """News was not collected successfully within NEWS_TTL_SECONDS."""
    if settings.data_mode != "live" or not settings.news_sources:
        return False
    with get_conn() as conn:
        at = conn.execute("SELECT MAX(finished_at) AS t FROM ingestion_log WHERE kind='text' AND status='ok' AND source <> 'cryptopanic_sample'").fetchone()["t"]
    return not at or time.time() - datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp() >= settings.news_ttl_seconds


def _brief(report: dict) -> dict:
    return {k: report.get(k) for k in ("started_at", "finished_at", "seconds", "status", "error", "engine", "live")} | {
        "steps": list(report.get("steps", {}).keys())
    }


def status() -> dict:
    raw = get_state("pipeline_status")
    data = json.loads(raw) if raw else {"running": False, "last": None}
    data["running"] = is_running()
    return data
