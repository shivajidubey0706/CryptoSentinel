"""Price-model predictions, evaluation results and the research signal."""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Query, Request

from app.coins import COIN_REGISTRY
from app.config import settings
from app.db import get_conn
from app.deps import limiter
from app.routers._util import clean, coin_symbol
from app.services import market_store, scheduler
from app.services import price_models as pm

router = APIRouter(prefix="/api/v1", tags=["predictions"])
log = logging.getLogger("cryptosentinel.predictions")

DISCLAIMER = ("Statistical estimates from historical data, for research and education. Not investment advice. "
              "Crypto prices are volatile; forecasts can be badly wrong.")


def _horizon(h: int) -> int:
    if h not in settings.pm_horizons:
        raise HTTPException(422, f"horizon must be one of {list(settings.pm_horizons)}")
    return h


def _stored(symbol: str, h: int, version: str):
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM pm_predictions WHERE version=? AND symbol=? AND horizon=? ORDER BY feature_date DESC LIMIT 1",
            (version, symbol, h)).fetchone()


def _latest_prediction(symbol: str, h: int, model: dict) -> tuple[dict | None, str | None]:
    """(stored prediction for the newest candle day, problem). Inference runs
    only when new candles have arrived since the last stored prediction; it
    never retrains. When inference is impossible the last stored prediction is
    returned with the reason, so one broken model never fails the request."""
    with get_conn() as conn:
        last_day = conn.execute("SELECT MAX(date) AS d FROM ohlcv_daily WHERE symbol=?", (symbol,)).fetchone()["d"]
    row = _stored(symbol, h, model["version"])
    if row is None or (last_day and row["feature_date"] < last_day):
        try:
            pm.predict(symbol, h, store=True)
        except pm.ModelUnavailable as exc:
            return (dict(row) if row else None), str(exc)
        except Exception:  # noqa: BLE001 — logged; visitors get a safe message
            log.exception("inference failed for %s h=%s", symbol, h)
            return (dict(row) if row else None), "The forecast could not be computed. The server log has the details."
        row = _stored(symbol, h, model["version"])
    return (dict(row) if row else None), None


def _currency(feature_date: str) -> dict:
    """Is this forecast built on the newest candle that should exist by now?"""
    expected = market_store.expected_candle_day()
    behind = max(0, (expected - date.fromisoformat(feature_date)).days)
    return {"status": "stale" if behind else "current", "expected_feature_date": expected.isoformat(), "days_behind": behind}


def _explain(ret: float, p_up: float | None, reg: str) -> dict:
    constant = reg in pm.BASELINES
    return {
        "constant_forecast": constant,
        "status_note": "'current' means the newest completed candle was available."
                       + (" The selected model is a baseline, so the predicted return stays the same until the next retraining;"
                          " only the reference price moves with the market." if constant else ""),
        # None when the forecast is exactly 0%: it states no direction
        "direction_agrees": None if ret == 0 or p_up is None else (ret > 0) == (p_up >= 0.5),
    }


def _ml_return(symbol: str, h: int) -> float | None:
    try:
        return (pm.predict(symbol, h, store=False) or {}).get("ml_predicted_return")
    except pm.ModelUnavailable:
        return None


def signal(metrics: dict, ml_pred: float | None | object = None) -> dict:
    """A stance is shown only when the evidence supports it: the best ML
    model must be significantly more accurate than no-change on validation and
    again on the test period (Diebold–Mariano p < 0.05), and its cost-aware
    backtest must beat both buy-and-hold and holding cash on the test period.
    Metrics stored before pm-1.2.0 lack the validation test and do not pass."""
    dm = metrics.get("dm_best_ml_vs_zero_test") or {}
    bt = (metrics.get("backtest") or {}).get("test") or {}
    checks = {
        "beats_no_change_on_validation": pm.significantly_better(metrics.get("dm_best_ml_vs_zero_validation")),
        "significant_on_test": pm.significantly_better(dm),
        "backtest_beats_buy_and_hold_on_test": bool(
            bt and bt["strategy"].get("sharpe") is not None and bt["buy_and_hold"].get("sharpe") is not None
            and bt["strategy"]["sharpe"] > bt["buy_and_hold"]["sharpe"] and bt["strategy"]["total_return"] > bt["buy_and_hold"]["total_return"]),
        # losing less than a falling coin is not enough: doing nothing earns 0%
        "backtest_beats_cash_on_test": bool(bt and bt["strategy"]["total_return"] > 0),
    }
    cost = 2 * (settings.fee_bps + settings.slippage_bps) / 10_000
    base = {"checks": checks, "round_trip_cost": cost, "dm_test": dm or None,
            "method": "Stance shown only if every check passes. Uses the best non-baseline regressor; "
                      "fees and slippage are included in the backtest."}
    if callable(ml_pred) and all(checks.values()):
        ml_pred = ml_pred()  # only computed when the evidence could support a stance
    if not all(checks.values()) or ml_pred is None:
        return base | {"status": "no_supported_signal",
                       "message": "No buy/sell stance: the evidence does not show this model reliably beating a no-change forecast after costs."}
    stance = "model_favours_holding" if ml_pred > cost else "model_favours_cash"
    return base | {"status": "research_signal", "stance": stance,
                   "message": "Research signal from a backtested rule. It is not a recommendation and ignores your own risk tolerance."}


def _segment(metrics: dict, name: str, seg: str, kind: str = "regression") -> dict | None:
    return (metrics.get(kind, {}).get(name) or {}).get(seg)


def horizon_payload(symbol: str, h: int) -> dict:
    model = pm.active_model(symbol, h)
    if not model:
        with get_conn() as conn:
            skipped = conn.execute("SELECT reason FROM pm_models WHERE symbol=? AND horizon=? ORDER BY created_at DESC LIMIT 1", (symbol, h)).fetchone()
        return {"available": False, "horizon": h,
                "reason": skipped["reason"] if skipped else "No trained model yet. Run: python scripts/pipeline.py train-price-models"}
    metrics = json.loads(model["metrics_json"])
    meta = json.loads(model["metadata_json"])
    pred, problem = _latest_prediction(symbol, h, model)
    reg, clf = model["regressor"], model["classifier"]
    with get_conn() as conn:
        hist = [dict(r) for r in conn.execute(
            """SELECT version, created_at, feature_date, target_date, reference_price, predicted_return, lower_return, upper_return,
                      p_up, regressor, realized_return FROM pm_predictions WHERE symbol=? AND horizon=? ORDER BY feature_date DESC LIMIT 60""",
            (symbol, h)).fetchall()]
    # A retrained model may forecast the same day again: show and count each day once, newest version first.
    by_day: dict[str, dict] = {}
    for x in sorted(hist, key=lambda x: x["created_at"], reverse=True):
        by_day.setdefault(x["feature_date"], x)
    for x in by_day.values():
        # after downtime a forecast can be stored when its outcome is already known
        x["made_before_outcome"] = x["created_at"][:10] <= x["target_date"]
    hist = sorted(by_day.values(), key=lambda x: x["feature_date"], reverse=True)
    realized = [x for x in hist if x["realized_return"] is not None and x["made_before_outcome"]]
    live_track = None
    if realized:
        err = [x["realized_return"] - x["predicted_return"] for x in realized]
        live_track = {"n": len(realized), "mae": sum(abs(e) for e in err) / len(err),
                      "inside_interval": sum(1 for x in realized if x["lower_return"] <= x["realized_return"] <= x["upper_return"]) / len(realized),
                      "note": "Live predictions made after training and later compared with what happened."}
    forecast = None
    if pred:
        forecast = {
            **_currency(pred["feature_date"]),
            "feature_date": pred["feature_date"], "target_date": pred["target_date"], "created_at": pred["created_at"],
            "reference_price": pred["reference_price"], "predicted_return": pred["predicted_return"],
            "predicted_price": pred["reference_price"] * (1 + pred["predicted_return"]),
            "lower_return": pred["lower_return"], "upper_return": pred["upper_return"],
            "lower_price": pred["reference_price"] * (1 + pred["lower_return"]),
            "upper_price": pred["reference_price"] * (1 + pred["upper_return"]),
            "p_up": pred["p_up"], "regressor": reg, "classifier": clf,
            "baseline_selected": reg in pm.BASELINES, "classifier_is_baseline": clf in pm.BASELINES,
            **_explain(pred["predicted_return"], pred["p_up"], reg),
            "interval_note": "80% range from the model's recent out-of-sample errors (empirical, not guaranteed).",
            "reference_note": f"Close of UTC day {pred['feature_date']} (last completed candle). The forecast is for the close of {pred['target_date']}.",
        }
    return {
        "available": True, "horizon": h, "problem": problem,
        "model": {"version": model["version"], "created_at": model["created_at"], "regressor": reg, "classifier": clf,
                  "regressor_label": pm.LABELS[reg], "classifier_label": pm.LABELS[clf],
                  "best_ml_regressor": metrics["best_ml_regressor"], "selection_rule": metrics.get("selection_rule"),
                  "trained_through": meta.get("train_end_final_fit"), "validation_range": meta["validation_range"],
                  "test_range": meta["test_range"], "history_start": meta["history_start"], "data_source": meta["data_source"]},
        "forecast": forecast,
        "evaluation": {
            "selected_regressor": {"validation": _segment(metrics, reg, "validation"), "test": _segment(metrics, reg, "test")},
            "no_change_baseline": {"validation": _segment(metrics, "zero", "validation"), "test": _segment(metrics, "zero", "test")},
            "best_ml": {"name": metrics["best_ml_regressor"], "validation": _segment(metrics, metrics["best_ml_regressor"], "validation"),
                        "test": _segment(metrics, metrics["best_ml_regressor"], "test")},
            "direction": {"validation": _segment(metrics, clf, "validation", "classification"), "test": _segment(metrics, clf, "test", "classification")},
            "interval": metrics.get("interval"),
        },
        "signal": signal(metrics, (lambda: _ml_return(symbol, h)) if pred and not problem else None),
        "history": hist,
        "live_track_record": live_track,
    }


@router.get("/predictions")
@limiter.limit("60/minute")
def predictions_overview(request: Request):
    scheduler.catch_up_in_background()
    out = []
    for symbol in settings.coins:
        row = {"symbol": symbol, "name": COIN_REGISTRY[symbol].name, "horizons": {}}
        for h in settings.pm_horizons:
            p = horizon_payload(symbol, h)
            ev = p.get("evaluation") or {}
            test_rmse = lambda key: ((ev.get(key) or {}).get("test") or {}).get("rmse")  # noqa: E731
            row["horizons"][str(h)] = {
                "available": p["available"], "reason": p.get("reason") or p.get("problem"),
                "forecast": p.get("forecast"), "signal_status": (p.get("signal") or {}).get("status"),
                "regressor": (p.get("model") or {}).get("regressor"),
                "test_rmse": test_rmse("selected_regressor"),
                "test_rmse_no_change": test_rmse("no_change_baseline"),
            }
        out.append(row)
    return clean({"coins": out, "horizons": list(settings.pm_horizons), "disclaimer": DISCLAIMER})


@router.get("/predictions/{symbol}")
@limiter.limit("60/minute")
def prediction_detail(request: Request, symbol: str):
    symbol = coin_symbol(symbol)
    scheduler.catch_up_in_background()
    return clean({"symbol": symbol, "name": COIN_REGISTRY[symbol].name,
                  "horizons": {str(h): horizon_payload(symbol, h) for h in settings.pm_horizons},
                  "disclaimer": DISCLAIMER})


@router.get("/price-models")
def price_models_list():
    with get_conn() as conn:
        rows = conn.execute("SELECT version, symbol, horizon, created_at, regressor, classifier, metrics_json, metadata_json FROM pm_models WHERE is_active=1").fetchall()
        skipped = conn.execute(
            """SELECT symbol, horizon, reason FROM pm_models m WHERE status='skipped' AND created_at = (
                 SELECT MAX(created_at) FROM pm_models WHERE symbol=m.symbol AND horizon=m.horizon)""").fetchall()
    models = []
    for r in rows:
        m, meta = json.loads(r["metrics_json"]), json.loads(r["metadata_json"])
        reg = m["regression"]
        best = m["best_ml_regressor"]
        models.append({
            "symbol": r["symbol"], "horizon": r["horizon"], "version": r["version"], "created_at": r["created_at"],
            "regressor": r["regressor"], "classifier": r["classifier"], "best_ml_regressor": best,
            "test_range": meta["test_range"], "validation_range": meta["validation_range"],
            "rmse": {seg: {n: (reg[n].get(seg) or {}).get("rmse") for n in pm.REGRESSORS} for seg in ("validation", "test")},
            "direction_acc_test": (m["classification"][r["classifier"]].get("test") or {}).get("accuracy"),
            "up_share_test": (m["classification"][r["classifier"]].get("test") or {}).get("up_share"),
            "brier_test": (m["classification"][r["classifier"]].get("test") or {}).get("brier"),
            "brier_base_rate_test": (m["classification"]["base_rate"].get("test") or {}).get("brier"),
            "interval_coverage_test": (m.get("interval") or {}).get("test_coverage"),
            "live_interval_coverage_test": (m.get("interval") or {}).get("live_test_coverage"),
            "dm_p_test": (m.get("dm_best_ml_vs_zero_test") or {}).get("p_value"),
            "dm_stat_test": (m.get("dm_best_ml_vs_zero_test") or {}).get("stat"),
            "dm_p_validation": (m.get("dm_best_ml_vs_zero_validation") or {}).get("p_value"),
            "beats_zero_on_validation": pm.significantly_better(m.get("dm_best_ml_vs_zero_validation")),
        })
    models.sort(key=lambda x: (settings.coins.index(x["symbol"]) if x["symbol"] in settings.coins else 99, x["horizon"]))
    return clean({"models": models, "skipped": [dict(s) for s in skipped], "labels": pm.LABELS, "code_version": pm.CODE_VERSION})


@router.get("/price-models/performance")
def price_model_performance(symbol: str, horizon: int = 1):
    symbol, horizon = coin_symbol(symbol), _horizon(horizon)
    model = pm.active_model(symbol, horizon)
    if not model:
        raise HTTPException(404, f"No trained price model for {symbol} at {horizon} day(s).")
    return clean({"symbol": symbol, "horizon": horizon, "version": model["version"], "created_at": model["created_at"],
                  "metrics": json.loads(model["metrics_json"]), "metadata": json.loads(model["metadata_json"]), "labels": pm.LABELS})


@router.get("/price-models/{symbol}/oos")
def price_model_oos(symbol: str, horizon: int = 1, segment: str | None = Query(None, pattern="^(validation|test)$")):
    symbol, horizon = coin_symbol(symbol), _horizon(horizon)
    model = pm.active_model(symbol, horizon)
    if not model:
        raise HTTPException(404, f"No trained price model for {symbol} at {horizon} day(s).")
    q = "SELECT date, segment, y_true, preds_json FROM pm_oos WHERE version=? AND symbol=? AND horizon=?"
    params: list = [model["version"], symbol, horizon]
    if segment:
        q += " AND segment=?"; params.append(segment)
    with get_conn() as conn:
        rows = conn.execute(q + " ORDER BY date", params).fetchall()
    return clean({"symbol": symbol, "horizon": horizon, "version": model["version"], "regressor": model["regressor"],
                  "rows": [{"date": r["date"], "target_date": (date.fromisoformat(r["date"]) + timedelta(days=horizon)).isoformat(), "segment": r["segment"], "actual": r["y_true"], **json.loads(r["preds_json"])} for r in rows],
                  "note": "`date` is the last day whose candle the forecast used; `target_date` is the day it is for. `actual` is the return from "
                          "the close of `date` to the close of `target_date`. Each prediction was made by a model trained only on outcomes known by `date`."})
