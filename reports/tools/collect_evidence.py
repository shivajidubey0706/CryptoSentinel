"""Collect the evidence behind every number in the project report.

Read-only: the SQLite database is opened in read-only mode, no job is run,
nothing is written except reports/assets/evidence.json. No secret values are
read: only variable NAMES are taken from the .env.example files.

    cd backend && python ../reports/tools/collect_evidence.py
"""

from __future__ import annotations

import importlib.metadata as md
import json
import re
import sqlite3
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
OUT = ROOT / "reports" / "assets" / "evidence.json"
sys.path.insert(0, str(BACKEND))

import main  # noqa: E402,F401  (loads every module and the FastAPI app)
from app.coins import COIN_REGISTRY  # noqa: E402
from app.config import settings  # noqa: E402
from app.routers import system  # noqa: E402
from app.services import price_models as pm  # noqa: E402


def ro():
    c = sqlite3.connect(f"file:{settings.database_path.as_posix()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def script(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, BACKEND / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def loc(paths, exts):
    files = lines = 0
    for base in paths:
        for p in base.rglob("*"):
            if p.suffix in exts and "node_modules" not in p.parts and ".next" not in p.parts and "__pycache__" not in p.parts:
                files += 1
                lines += sum(1 for _ in p.open(encoding="utf-8", errors="ignore"))
    return {"files": files, "lines": lines}


def versions():
    py = {k: md.version(k) for k in ("fastapi", "uvicorn", "pydantic", "slowapi", "httpx", "pandas", "numpy", "scipy",
                                     "scikit-learn", "statsmodels", "joblib", "vaderSentiment", "feedparser", "python-dotenv", "pytest")}
    fe = {}
    for pkg in ("next", "react", "react-dom", "typescript", "tailwindcss", "swr", "lightweight-charts", "eslint"):
        pj = FRONTEND / "node_modules" / pkg / "package.json"
        fe[pkg] = json.loads(pj.read_text(encoding="utf-8"))["version"] if pj.exists() else None
    node = subprocess.run(["node", "-v"], capture_output=True, text=True).stdout.strip()
    return {"python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version, "python_packages": py, "frontend_packages": fe, "node": node}


def endpoints():
    from fastapi.routing import APIRoute
    out = []
    limits = getattr(main.app.state.limiter, "_route_limits", {})
    from app.routers import account, assistant, market, predictions, system as sysr
    # FastAPI 0.16x keeps included routers as lazy entries, so take their routes from the routers themselves
    candidates = list(main.app.routes) + [r for mod in (market, predictions, account, sysr, assistant) for r in mod.router.routes]
    for r in candidates:
        if not isinstance(r, APIRoute):
            continue
        deps = {d.call.__name__ for d in r.dependant.dependencies if d.call}
        sub = {dd.call.__name__ for d in r.dependant.dependencies for dd in d.dependencies if dd.call}
        alldeps = deps | sub
        auth = ("job token" if "require_job_token" in alldeps or r.endpoint.__name__ in {"job_refresh", "job_train"} else
                "session + CSRF" if "csrf_protected" in alldeps else
                "session" if "current_user" in alldeps else
                "app header" if "same_site_form" in alldeps else "public")
        key = f"{r.endpoint.__module__}.{r.endpoint.__name__}"
        lim = [str(l.limit) for l in limits.get(key, [])]
        out.append({"methods": sorted(m for m in r.methods if m != "HEAD"), "path": r.path, "name": r.endpoint.__name__,
                    "module": r.endpoint.__module__, "auth": auth, "rate_limit": lim, "summary": (r.endpoint.__doc__ or "").strip().split("\n")[0][:140]})
    return out


def frontend_pages():
    pages = []
    for p in sorted((FRONTEND / "app").rglob("page.tsx")):
        rel = p.parent.relative_to(FRONTEND / "app").as_posix()
        pages.append("/" if rel == "." else "/" + rel)
    return pages


def env_names():
    out = {}
    for f in (BACKEND / ".env.example", FRONTEND / ".env.example"):
        names = [m.group(1) for m in re.finditer(r"^([A-Z][A-Z0-9_]+)=", f.read_text(encoding="utf-8"), re.M)]
        out[f.relative_to(ROOT).as_posix()] = names
    return out


def dataset(c):
    audit = script("audit_candles").audit()
    per = []
    for r in c.execute("""SELECT symbol, provider, COUNT(*) n, MIN(date) first, MAX(date) last,
            SUM(quote_volume IS NULL) qv_null, SUM(trade_count IS NULL) tc_null, SUM(taker_buy_quote_volume IS NULL) tb_null,
            SUM(base_volume IS NULL) bv_null, MIN(fetched_at) fetched_first, MAX(fetched_at) fetched_last,
            MIN(low) min_low, MAX(high) max_high, MAX(pair) pair, MAX(quote_currency) quote
            FROM ohlcv_daily GROUP BY symbol, provider ORDER BY first, symbol"""):
        per.append(dict(r))
    by_year = [dict(r) for r in c.execute("SELECT substr(date,1,4) year, COUNT(*) n, COUNT(DISTINCT symbol) coins FROM ohlcv_daily GROUP BY 1 ORDER BY 1")]
    providers = [dict(r) for r in c.execute("SELECT provider, COUNT(*) n FROM ohlcv_daily GROUP BY 1")]
    tick = [dict(r) for r in c.execute("SELECT symbol, provider, pair, quote_currency, fetched_at, last_price, change_pct_24h, quote_volume_24h, trade_count_24h FROM exchange_tickers ORDER BY symbol")]
    snap = dict(c.execute("SELECT COUNT(*) n, MIN(fetched_at) first, MAX(fetched_at) last, COUNT(DISTINCT fetched_at) batches FROM market_snapshots").fetchone())
    snap_latest = [dict(r) for r in c.execute("""SELECT symbol, price_usd, market_cap_usd, market_cap_rank, volume_24h_usd, circulating_supply, fetched_at
            FROM market_snapshots WHERE fetched_at = (SELECT MAX(fetched_at) FROM market_snapshots) ORDER BY market_cap_rank""")]
    now = datetime.now(timezone.utc)
    age = lambda ts: (now - datetime.fromisoformat(ts.replace("Z", "+00:00"))).total_seconds() if ts else None  # noqa: E731
    return {"audit": audit, "per_series": per, "by_year": by_year, "providers": providers, "tickers": tick,
            "tickers_age_seconds": age(max(t["fetched_at"] for t in tick)) if tick else None,
            "snapshots": snap, "snapshots_latest": snap_latest, "snapshot_age_seconds": age(snap["last"]),
            "retention_days": settings.snapshot_retention_days}


def schema(c):
    tables = {}
    for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall():
        cols = [{"name": r["name"], "type": r["type"], "pk": r["pk"], "notnull": r["notnull"]} for r in c.execute(f'PRAGMA table_info("{name}")')]
        fks = [{"from": r["from"], "table": r["table"], "to": r["to"]} for r in c.execute(f'PRAGMA foreign_key_list("{name}")')]
        n = c.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        tables[name] = {"rows": n, "columns": cols, "foreign_keys": fks}
    idx = [dict(r) for r in c.execute("SELECT name, tbl_name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'")]
    ver = c.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
    return {"tables": tables, "indexes": idx, "schema_version": ver}


def models(c):
    rows = []
    for r in c.execute("SELECT * FROM pm_models WHERE is_active=1 ORDER BY symbol, horizon"):
        m, meta = json.loads(r["metrics_json"]), json.loads(r["metadata_json"])
        reg, best = m["selected_regressor"], m["best_ml_regressor"]
        rv = lambda n, seg, k="rmse": (m["regression"][n].get(seg) or {}).get(k)  # noqa: E731
        clf = m["selected_classifier"]
        dm = m.get("dm_best_ml_vs_zero_test") or {}
        rows.append({
            "symbol": r["symbol"], "horizon": r["horizon"], "version": r["version"], "regressor": reg, "classifier": clf, "best_ml": best,
            "val_rmse_zero": rv("zero", "validation"), "val_rmse_best_ml": rv(best, "validation"), "val_rmse_selected": rv(reg, "validation"),
            "test_rmse_zero": rv("zero", "test"), "test_rmse_selected": rv(reg, "test"), "test_rmse_best_ml": rv(best, "test"),
            "test_mae_selected": rv(reg, "test", "mae"), "test_mae_zero": rv("zero", "test", "mae"),
            "test_dir_acc_best_ml": rv(best, "test", "direction_acc"), "test_up_share": rv("zero", "test", "up_share"),
            "test_n": rv("zero", "test", "n"), "val_n": rv("zero", "validation", "n"),
            "test_brier_selected_clf": (m["classification"][clf].get("test") or {}).get("brier"),
            "test_brier_base_rate": (m["classification"]["base_rate"].get("test") or {}).get("brier"),
            "test_acc_selected_clf": (m["classification"][clf].get("test") or {}).get("accuracy"),
            "interval_coverage_test": (m.get("interval") or {}).get("test_coverage"),
            "dm_stat": dm.get("stat"), "dm_p": dm.get("p_value"), "beats_zero_on_validation": m.get("beats_zero_on_validation"),
            "validation_range": meta["validation_range"], "test_range": meta["test_range"], "history_start": meta["history_start"],
            "n_train_final": meta["n_train_final"], "backtest": m.get("backtest"),
        })
    any_meta = json.loads(c.execute("SELECT metadata_json FROM pm_models WHERE is_active=1 LIMIT 1").fetchone()[0])
    preds = dict(c.execute("SELECT COUNT(*) n, MIN(feature_date) first, MAX(feature_date) last, SUM(realized_return IS NOT NULL) realized FROM pm_predictions").fetchone())
    versions = [dict(r) for r in c.execute("SELECT version, COUNT(*) n, SUM(is_active) active, MIN(created_at) created FROM pm_models GROUP BY version")]
    oos = dict(c.execute("SELECT COUNT(*) n, SUM(segment='validation') val, SUM(segment='test') test FROM pm_oos WHERE version IN (SELECT version FROM pm_models WHERE is_active=1)").fetchone())
    return {"rows": rows, "meta_example": any_meta, "predictions": preds, "versions": versions, "oos_rows": oos,
            "verify": script("verify_models").verify(), "code_version": pm.CODE_VERSION,
            "features": {"coin": pm.COIN_FEATURES, "btc": pm.BTC_FEATURES, "required": pm.REQUIRED},
            "config": {"horizons": list(settings.pm_horizons), "min_train_days": settings.pm_min_train_days, "test_days": settings.pm_test_days,
                       "refit_every": settings.pm_refit_every, "fee_bps": settings.fee_bps, "slippage_bps": settings.slippage_bps, "seed": settings.random_seed}}


def research(c):
    run = c.execute("SELECT * FROM model_runs ORDER BY created_at DESC LIMIT 1").fetchone()
    evals = [dict(r) | {"metrics": json.loads(r["metrics_json"])} for r in c.execute("SELECT run_id, symbol, horizon, selected_model, data_start, data_end, metrics_json FROM model_evaluations")]
    for e in evals:
        e.pop("metrics_json", None)
    engines = [dict(r) | {"metrics": json.loads(r["metrics_json"])} for r in c.execute("SELECT engine, segment, n, metrics_json FROM sentiment_engine_evaluations")]
    for e in engines:
        e.pop("metrics_json", None)
    texts = [dict(r) for r in c.execute("SELECT source_type, COUNT(*) n, MIN(published_date) first, MAX(published_date) last FROM text_records GROUP BY 1")]
    prices = [dict(r) for r in c.execute("SELECT symbol, source, COUNT(*) n, MIN(date) first, MAX(date) last FROM market_prices GROUP BY 1, 2")]
    return {"run": {k: run[k] for k in ("run_id", "created_at", "status", "data_mode", "engine")} | {"summary": json.loads(run["summary_json"] or "{}")} if run else None,
            "evaluations": evals, "engines": engines, "texts": texts, "prices": prices,
            "daily_sentiment": dict(c.execute("SELECT COUNT(*) n, MIN(date) first, MAX(date) last FROM daily_sentiment").fetchone()),
            "scores": c.execute("SELECT COUNT(*) FROM sentiment_scores").fetchone()[0]}


def jobs(c):
    by = [dict(r) for r in c.execute("SELECT job, trigger, status, COUNT(*) n, MIN(started_at) first, MAX(started_at) last FROM job_runs GROUP BY 1,2,3 ORDER BY 1,2,3")]
    return {"by_job": by, "total": c.execute("SELECT COUNT(*) FROM job_runs").fetchone()[0],
            "errors": [dict(r) for r in c.execute("SELECT job, started_at, error FROM job_runs WHERE status != 'ok' ORDER BY id")],
            "running": c.execute("SELECT COUNT(*) FROM job_runs WHERE status='running'").fetchone()[0]}


def main_():
    c = ro()
    status = system.data_status()
    ev = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "generated_on": date.today().isoformat(),
        "repo": {"backend_python": loc([BACKEND / "app", BACKEND / "main.py"] if False else [BACKEND / "app"], {".py"}),
                 "backend_main": sum(1 for _ in (BACKEND / "main.py").open(encoding="utf-8")),
                 "backend_scripts": loc([BACKEND / "scripts"], {".py"}), "backend_tests": loc([BACKEND / "tests"], {".py"}),
                 "frontend": loc([FRONTEND / "app", FRONTEND / "components", FRONTEND / "lib"], {".ts", ".tsx"}),
                 "frontend_css": loc([FRONTEND / "app"], {".css"}), "docs": sorted(p.name for p in (ROOT / "docs").glob("*.md"))},
        "versions": versions(),
        "coins": [{"symbol": s, "name": COIN_REGISTRY[s].name, "coingecko_id": COIN_REGISTRY[s].coingecko_id,
                   "binance_symbol": COIN_REGISTRY[s].binance_symbol, "coinbase_product": COIN_REGISTRY[s].coinbase_product} for s in settings.coins],
        "settings": {"ohlcv_providers": list(settings.ohlcv_providers), "quote_ttl": settings.quote_ttl_seconds, "snapshot_ttl": settings.snapshot_ttl_seconds,
                     "stale_after": settings.stale_after_seconds, "backfill_start": settings.backfill_start, "daily_refresh_utc": settings.daily_refresh_utc,
                     "weekly_train_weekday": settings.weekly_train_weekday, "scheduler_enabled": settings.scheduler_enabled,
                     "http_timeout": settings.http_timeout, "http_retries": settings.http_retries, "data_mode": settings.data_mode},
        "endpoints": endpoints(), "frontend_pages": frontend_pages(), "env_variable_names": env_names(),
        "dataset": dataset(c), "schema": schema(c), "models": models(c), "research": research(c), "jobs": jobs(c),
        "status": {"providers": status["providers"], "scheduler": status["scheduler"], "job_endpoints": status["job_endpoints"],
                   "candles": {k: v for k, v in status["candles"].items() if k != "coverage"}, "price_models": status["price_models"],
                   "tickers": status["tickers"], "snapshots": status["snapshots"]},
        "users": {"accounts": c.execute("SELECT COUNT(*) FROM users").fetchone()[0], "sessions": c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(ev, indent=1, default=str), encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main_()
