"""Price-model training, evaluation, persistence and inference.

Target
    For coin c, horizon h (days) and UTC day t:
        R(t, h) = close(t + h) / close(t) − 1
    The prediction is made at the close of day t (00:00 UTC on t+1) using
    only candles up to and including day t. Direction = sign(R) > 0.

Features (all causal, see `build_features`)
    returns and momentum, realised and range-based volatility, candle shape,
    moving-average gaps, RSI, MACD, exchange volume and trade-count changes,
    taker-buy share, and BTC context (for coins other than BTC).

Candidates
    regression:     zero (no change), hist_mean, ridge, hgb (histogram gradient boosting)
    classification: base_rate (training up-share), logit, hgb_clf

Evaluation (no shuffling anywhere)
    1. Rows are ordered by date. The last PM_TEST_DAYS labelled days form the
       TEST period; everything before it is available for VALIDATION.
    2. Expanding walk-forward from PM_MIN_TRAIN_DAYS after the first usable
       row, refitting every PM_REFIT_EVERY_DAYS. A block starting at day s
       trains on rows with t ≤ s − h only (embargo: their targets are fully
       known at s), so overlapping h-day labels never leak.
    3. Imputation and scaling are fitted inside each pipeline on that refit's
       training rows only.
    4. Model selection (lowest validation RMSE / Brier, baselines included)
       uses validation predictions only. Test predictions are produced by
       the same walk-forward but never influence any choice.
    5. The 80% interval uses the selected regressor's validation residual
       quantiles; its coverage is then measured on the test period.
    6. After evaluation the selected models are refitted on all labelled rows
       and saved as a versioned artefact. Inference loads that artefact; it
       never retrains on a request.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, RidgeCV
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.coins import COIN_REGISTRY
from app.config import BACKEND_DIR, settings
from app.db import get_conn, utc_now
from app.services import indicators as ti
from app.services.evaluation import diebold_mariano, forecast_metrics, volatility_regime
from app.services.jobs import JobRun, job_lock
from app.services.market_store import candles

log = logging.getLogger("cryptosentinel.price_models")

CODE_VERSION = "pm-1.0.0"
ARTIFACT_DIR = BACKEND_DIR / "data" / "models" / "price"

COIN_FEATURES = [
    "r_1", "r_lag1", "r_lag2", "r_lag3", "mom_7", "mom_30", "mom_90",
    "vol_7", "vol_30", "vol_ratio", "park_vol_14", "hl_range", "close_pos",
    "ema12_gap", "ema26_gap", "sma50_gap", "sma200_gap", "rsi_14", "macd_hist_n",
    "qvol_chg", "trades_chg", "taker_buy_share", "drawdown_365",
]
BTC_FEATURES = ["btc_r_1", "btc_mom_7", "btc_vol_30", "btc_sma200_gap"]
REQUIRED = ["r_1", "r_lag2", "mom_30", "vol_30"]   # rows missing these are still warming up

REGRESSORS = ["zero", "hist_mean", "ridge", "hgb"]
CLASSIFIERS = ["base_rate", "logit", "hgb_clf"]
BASELINES = {"zero", "hist_mean", "base_rate"}
LABELS = {
    "zero": "No-change baseline (predicts 0%)",
    "hist_mean": "Historical-mean baseline",
    "ridge": "Ridge regression",
    "hgb": "Gradient boosting (histogram)",
    "base_rate": "Base-rate baseline (training up-share)",
    "logit": "Logistic regression",
    "hgb_clf": "Gradient boosting classifier",
}


# ── Features ───────────────────────────────────────────────────────────────

def _coin_features(df: pd.DataFrame) -> pd.DataFrame:
    c, h, l, o = (df[k].astype(float) for k in ("close", "high", "low", "open"))
    r = np.log(c).diff()
    f = pd.DataFrame(index=df.index)
    f["r_1"] = r
    for k in (1, 2, 3):
        f[f"r_lag{k}"] = r.shift(k)
    for n in (7, 30, 90):
        f[f"mom_{n}"] = r.rolling(n, min_periods=int(n * 0.8)).sum()
    f["vol_7"] = r.rolling(7, min_periods=6).std()
    f["vol_30"] = r.rolling(30, min_periods=25).std()
    f["vol_ratio"] = f["vol_7"] / f["vol_30"]
    hl = np.log(h / l)
    f["park_vol_14"] = np.sqrt((hl**2).rolling(14, min_periods=12).mean() / (4 * math.log(2)))
    f["hl_range"] = hl
    f["close_pos"] = ((c - l) / (h - l)).where(h > l)
    f["ema12_gap"] = c / ti.ema(c, 12) - 1
    f["ema26_gap"] = c / ti.ema(c, 26) - 1
    f["sma50_gap"] = c / ti.sma(c, 50) - 1
    f["sma200_gap"] = c / ti.sma(c, 200) - 1
    f["rsi_14"] = ti.rsi(c) / 100
    f["macd_hist_n"] = ti.macd(c)["macd_hist"] / c
    qv = df["quote_volume"].astype(float).where(lambda v: v > 0)
    f["qvol_chg"] = np.log(qv / qv.shift(1).rolling(30, min_periods=20).mean())
    tc = df["trade_count"].astype(float).where(lambda v: v > 0)
    f["trades_chg"] = np.log(tc / tc.shift(1).rolling(30, min_periods=20).mean())
    f["taker_buy_share"] = (df["taker_buy_quote_volume"].astype(float) / qv)
    f["drawdown_365"] = c / c.rolling(365, min_periods=30).max() - 1
    return f.replace([np.inf, -np.inf], np.nan)


def build_features(df: pd.DataFrame, btc: pd.DataFrame | None) -> pd.DataFrame:
    """Row t holds features known at the close of day t. `df` and `btc` must
    be candle frames on complete calendar indexes (gaps as NaN)."""
    f = _coin_features(df)
    if btc is not None and not btc.empty:
        b = _coin_features(btc).reindex(f.index)
        f["btc_r_1"], f["btc_mom_7"] = b["r_1"], b["mom_7"]
        f["btc_vol_30"], f["btc_sma200_gap"] = b["vol_30"], b["sma200_gap"]
    return f


def add_targets(frame: pd.DataFrame, close: pd.Series, horizons) -> pd.DataFrame:
    for h in horizons:
        frame[f"y_{h}"] = close.shift(-h) / close - 1
    return frame


def dataset(symbol: str) -> tuple[pd.DataFrame, list[str]]:
    df = candles(symbol)
    if df.empty:
        return pd.DataFrame(), []
    btc = candles("BTC") if symbol != "BTC" else None
    feats = build_features(df, btc)
    cols = COIN_FEATURES + (BTC_FEATURES if btc is not None and not btc.empty else [])
    data = feats[cols].copy()
    data["close"] = df["close"].astype(float)
    data["provider"] = df["provider"]
    data = add_targets(data, data["close"], settings.pm_horizons)
    return data, cols


# ── Model factories ────────────────────────────────────────────────────────

def _linear(model) -> Pipeline:
    return Pipeline([("impute", SimpleImputer(strategy="median", add_indicator=True)),
                     ("scale", StandardScaler()), ("model", model)])


def make_regressor(name: str, seed: int):
    if name == "ridge":
        return _linear(RidgeCV(alphas=np.logspace(-1, 4, 30)))
    if name == "hgb":
        return HistGradientBoostingRegressor(max_iter=150, learning_rate=0.03, max_depth=3, min_samples_leaf=40,
                                             l2_regularization=1.0, random_state=seed)
    raise ValueError(name)


def make_classifier(name: str, seed: int):
    if name == "logit":
        return _linear(LogisticRegression(C=0.05, max_iter=2000, random_state=seed))
    if name == "hgb_clf":
        return HistGradientBoostingClassifier(max_iter=150, learning_rate=0.03, max_depth=3, min_samples_leaf=40,
                                              l2_regularization=1.0, random_state=seed)
    raise ValueError(name)


def _fit_reg(name: str, X: pd.DataFrame, y: pd.Series, seed: int):
    if name == "zero":
        return ("const", 0.0)
    if name == "hist_mean":
        return ("const", float(y.mean()))
    return make_regressor(name, seed).fit(X, y)


def _fit_clf(name: str, X: pd.DataFrame, y: pd.Series, seed: int):
    if name == "base_rate" or y.nunique() < 2:
        return ("const", float(y.mean()))
    return make_classifier(name, seed).fit(X, y)


def _predict_reg(model, X: pd.DataFrame) -> np.ndarray:
    if isinstance(model, tuple):
        return np.full(len(X), model[1])
    return model.predict(X)


def _predict_proba(model, X: pd.DataFrame) -> np.ndarray:
    if isinstance(model, tuple):
        return np.full(len(X), model[1])
    classes = list(model.classes_)
    return model.predict_proba(X)[:, classes.index(1)]


# ── Walk-forward ───────────────────────────────────────────────────────────

def split_dates(labelled: pd.DataFrame, horizon: int) -> dict | None:
    if labelled.empty:
        return None
    first, last = labelled.index.min(), labelled.index.max()
    test_start = last - timedelta(days=settings.pm_test_days - 1)
    first_oos = first + timedelta(days=settings.pm_min_train_days)
    if (test_start - first_oos).days < 180:
        return None
    return {"first": first, "first_oos": first_oos, "test_start": test_start, "last": last}


def walk_forward(data: pd.DataFrame, cols: list[str], horizon: int, seed: int) -> tuple[pd.DataFrame, dict | None]:
    target = f"y_{horizon}"
    labelled = data.dropna(subset=REQUIRED + [target])
    split = split_dates(labelled, horizon)
    if split is None:
        return pd.DataFrame(), None
    rows = []
    block = split["first_oos"]
    while block <= split["last"]:
        block_end = block + timedelta(days=settings.pm_refit_every)
        test = labelled[(labelled.index >= block) & (labelled.index < block_end)]
        train = labelled[labelled.index <= block - timedelta(days=horizon)]
        if len(test) and len(train) >= 200:
            X, y = train[cols], train[target]
            yb = (y > 0).astype(int)
            preds = {}
            for name in REGRESSORS:
                preds[name] = _predict_reg(_fit_reg(name, X, y, seed), test[cols])
            for name in CLASSIFIERS:
                preds[f"p_up:{name}"] = _predict_proba(_fit_clf(name, X, yb, seed), test[cols])
            for i, d in enumerate(test.index):
                row = {"date": d, "y_true": float(test[target].iloc[i]), "train_mean": float(y.mean())}
                row.update({k: float(v[i]) for k, v in preds.items()})
                rows.append(row)
        block = block_end
    bt = pd.DataFrame(rows)
    if bt.empty:
        return bt, None
    bt["segment"] = np.where(bt["date"] >= split["test_start"], "test", "validation")
    regime = volatility_regime(data["vol_30"])
    bt["regime"] = bt["date"].map(regime)
    return bt, split


def _clf_metrics(y: np.ndarray, p: np.ndarray) -> dict:
    yb = (y > 0).astype(int)
    pred = (p >= 0.5).astype(int)
    tp = int(((pred == 1) & (yb == 1)).sum())
    out = {
        "n": int(len(y)), "up_share": float(yb.mean()),
        "accuracy": float((pred == yb).mean()),
        "precision_up": float(tp / pred.sum()) if pred.sum() else None,
        "recall_up": float(tp / yb.sum()) if yb.sum() else None,
        "predicted_up_share": float(pred.mean()),
        "brier": float(brier_score_loss(yb, np.clip(p, 0, 1))),
        "log_loss": float(log_loss(yb, np.clip(p, 1e-6, 1 - 1e-6), labels=[0, 1])),
        "roc_auc": float(roc_auc_score(yb, p)) if yb.min() != yb.max() and np.ptp(p) > 0 else None,
    }
    return out


def backtest(bt: pd.DataFrame, model: str) -> dict:
    """Research backtest for 1-day horizons: hold the coin for the next day
    when the model's predicted return exceeds the round-trip trading cost,
    otherwise hold cash. Costs (fee + slippage, per side) are charged on every
    change of position. Compared with buy-and-hold over the same days."""
    cost = (settings.fee_bps + settings.slippage_bps) / 10_000
    out = {"rule": f"long when predicted 1-day return > {2 * cost:.2%} (round-trip cost), else cash",
           "fee_bps_per_side": settings.fee_bps, "slippage_bps_per_side": settings.slippage_bps, "model": model}
    for seg, g in bt.groupby("segment"):
        g = g.sort_values("date")
        y = g["y_true"].to_numpy()
        pos = (g[model].to_numpy() > 2 * cost).astype(float)
        changes = np.abs(np.diff(np.concatenate([[0.0], pos])))
        strat = pos * y - changes * cost
        bh = y.copy()
        bh[0] -= cost

        def stats(r: np.ndarray) -> dict:
            eq = np.cumprod(1 + r)
            n = len(r)
            ann_ret = eq[-1] ** (365 / n) - 1 if n else None
            vol = float(np.std(r) * math.sqrt(365))
            return {"total_return": float(eq[-1] - 1), "ann_return": float(ann_ret), "ann_vol": vol,
                    "sharpe": float(np.mean(r) / np.std(r) * math.sqrt(365)) if np.std(r) > 0 else None,
                    "max_drawdown": float((eq / np.maximum.accumulate(eq) - 1).min())}

        out[seg] = {
            "start": g["date"].iloc[0].strftime("%Y-%m-%d"), "end": g["date"].iloc[-1].strftime("%Y-%m-%d"), "days": int(len(g)),
            "strategy": stats(strat) | {"exposure": float(pos.mean()), "trades": int(changes.sum()),
                                        "hit_rate": float((y[pos == 1] > 0).mean()) if pos.sum() else None},
            "buy_and_hold": stats(bh),
        }
    return out


def summarise(bt: pd.DataFrame, horizon: int) -> dict:
    s: dict = {"regression": {}, "classification": {}, "regimes": {}}
    for seg, g in bt.groupby("segment"):
        y = g["y_true"].to_numpy()
        for name in REGRESSORS:
            s["regression"].setdefault(name, {"label": LABELS[name]})[seg] = forecast_metrics(y, g[name].to_numpy(), g["train_mean"].to_numpy())
        for name in CLASSIFIERS:
            s["classification"].setdefault(name, {"label": LABELS[name]})[seg] = _clf_metrics(y, g[f"p_up:{name}"].to_numpy())
        for reg, gr in g.groupby("regime"):
            s["regimes"].setdefault(seg, {})[reg] = {n: forecast_metrics(gr["y_true"].to_numpy(), gr[n].to_numpy())["rmse"] for n in REGRESSORS} | {"n": int(len(gr))}

    val_rmse = {n: m["validation"]["rmse"] for n, m in s["regression"].items() if "validation" in m}
    val_brier = {n: m["validation"]["brier"] for n, m in s["classification"].items() if "validation" in m}
    reg = min(val_rmse, key=val_rmse.get)
    clf = min(val_brier, key=val_brier.get)
    best_ml = min((n for n in val_rmse if n not in BASELINES), key=val_rmse.get)
    s.update({"selected_regressor": reg, "selected_classifier": clf, "best_ml_regressor": best_ml,
              "selection_rule": "lowest validation RMSE (regression) / Brier score (direction); baselines included",
              "beats_zero_on_validation": val_rmse[best_ml] < val_rmse["zero"]})

    # Interval from validation residuals of the selected regressor, coverage measured on test.
    val = bt[bt["segment"] == "validation"]
    test = bt[bt["segment"] == "test"]
    resid = (val["y_true"] - val[reg]).to_numpy()
    lo, hi = np.quantile(resid, [0.1, 0.9])
    s["interval"] = {"level": 0.8, "lower_resid": float(lo), "upper_resid": float(hi), "source": "validation residuals"}
    if len(test):
        inside = (test["y_true"] >= test[reg] + lo) & (test["y_true"] <= test[reg] + hi)
        s["interval"]["test_coverage"] = float(inside.mean())

    # Is the best ML model significantly different from no-change on test?
    if len(test) >= 30:
        dm = diebold_mariano((test["y_true"] - test[best_ml]).to_numpy(), test["y_true"].to_numpy(), horizon)
        s["dm_best_ml_vs_zero_test"] = dm | {"note": "negative statistic = ML model more accurate than predicting no change"}
    s["backtest"] = backtest(bt, best_ml) if horizon == 1 else None
    return s


# ── Training orchestration ─────────────────────────────────────────────────

def _version() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    cfg = json.dumps({"code": CODE_VERSION, "h": settings.pm_horizons, "test": settings.pm_test_days,
                      "min": settings.pm_min_train_days, "refit": settings.pm_refit_every, "seed": settings.random_seed}, sort_keys=True)
    return f"pm-{stamp}-{hashlib.sha1(cfg.encode()).hexdigest()[:6]}"


def train(symbols: list[str] | None = None, trigger: str = "cli") -> dict:
    lock = job_lock("train_price_models")
    if not lock.acquire(blocking=False):
        raise RuntimeError("price-model training is already running")
    try:
        with JobRun("train_price_models", trigger) as run:
            version = _version()
            seed = settings.random_seed
            out_dir = ARTIFACT_DIR / version
            out_dir.mkdir(parents=True, exist_ok=True)
            report: dict = {"version": version, "models": {}}
            for symbol in symbols or list(settings.coins):
                data, cols = dataset(symbol)
                for h in settings.pm_horizons:
                    key = f"{symbol}:{h}"
                    try:
                        res = _train_one(version, symbol, h, data, cols, seed, out_dir)
                    except Exception as exc:  # noqa: BLE001 — one coin failing must not stop the others
                        log.exception("training failed for %s h=%s", symbol, h)
                        res = {"status": "error", "reason": f"{type(exc).__name__}: {exc}"}
                    report["models"][key] = res
                    if res["status"] == "ok":
                        run.n_inserted += 1
            bad = [k for k, v in report["models"].items() if v["status"] == "error"]
            run.details = {"version": version, "summary": {k: {kk: v.get(kk) for kk in ("status", "regressor", "classifier", "reason")} for k, v in report["models"].items()}}
            if bad:
                run.status, run.error = "partial", f"failed: {', '.join(bad)}"
            return report
    finally:
        lock.release()


def _train_one(version: str, symbol: str, h: int, data: pd.DataFrame, cols: list[str], seed: int, out_dir: Path) -> dict:
    created = utc_now()
    meta: dict = {"code_version": CODE_VERSION, "symbol": symbol, "horizon_days": h, "features": cols,
                  "target": f"close(t+{h}) / close(t) - 1, prediction made at the close of UTC day t",
                  "validation": "expanding walk-forward, refit every %d days, %d-day embargo, final %d days held out as test"
                                % (settings.pm_refit_every, h, settings.pm_test_days),
                  "seed": seed}
    bt, split = walk_forward(data, cols, h, seed) if not data.empty else (pd.DataFrame(), None)
    if bt.empty or split is None:
        reason = "not enough history for a validation and a test period"
        with get_conn() as conn:
            conn.execute("INSERT INTO pm_models(version, symbol, horizon, created_at, status, reason, metadata_json) VALUES (?,?,?,?,?,?,?)",
                         (version, symbol, h, created, "skipped", reason, json.dumps(meta)))
        return {"status": "skipped", "reason": reason}

    summ = summarise(bt, h)
    target = f"y_{h}"
    labelled = data.dropna(subset=REQUIRED + [target])
    X, y = labelled[cols], labelled[target]
    reg_name, clf_name, ml_name = summ["selected_regressor"], summ["selected_classifier"], summ["best_ml_regressor"]
    reg = _fit_reg(reg_name, X, y, seed)
    clf = _fit_clf(clf_name, X, (y > 0).astype(int), seed)
    ml = reg if ml_name == reg_name else _fit_reg(ml_name, X, y, seed)
    recent = bt.sort_values("date").tail(365)
    lo, hi = np.quantile(recent["y_true"] - recent[reg_name], [0.1, 0.9])

    meta.update({
        "data_source": data["provider"].dropna().value_counts().to_dict(),
        "history_start": data["close"].dropna().index.min().strftime("%Y-%m-%d"),
        "train_end_final_fit": labelled.index.max().strftime("%Y-%m-%d"),
        "validation_range": [split["first_oos"].strftime("%Y-%m-%d"), (split["test_start"] - timedelta(days=1)).strftime("%Y-%m-%d")],
        "test_range": [split["test_start"].strftime("%Y-%m-%d"), split["last"].strftime("%Y-%m-%d")],
        "n_train_final": int(len(labelled)),
        "params": {"ridge_alphas": "logspace(-1, 4, 30) via RidgeCV",
                   "hgb": "max_iter=150, lr=0.03, max_depth=3, min_samples_leaf=40, l2=1.0",
                   "logit": "C=0.05, L2", "refit_every_days": settings.pm_refit_every,
                   "min_train_days": settings.pm_min_train_days},
        "live_interval": {"level": 0.8, "lower_resid": float(lo), "upper_resid": float(hi),
                          "source": "last 365 out-of-sample residuals of the selected regressor"},
    })
    path = out_dir / f"{symbol}_h{h}.joblib"
    joblib.dump({"regressor": reg, "classifier": clf, "ml_regressor": ml, "names": (reg_name, clf_name, ml_name),
                 "features": cols, "meta": meta}, path)

    oos = []
    for _, r in bt.iterrows():
        preds = {n: round(float(r[n]), 8) for n in REGRESSORS}
        preds["p_up"] = round(float(r[f"p_up:{clf_name}"]), 6)
        oos.append((version, symbol, h, r["date"].strftime("%Y-%m-%d"), r["segment"], float(r["y_true"]), json.dumps(preds)))
    with get_conn() as conn:
        conn.executemany("INSERT OR REPLACE INTO pm_oos(version, symbol, horizon, date, segment, y_true, preds_json) VALUES (?,?,?,?,?,?,?)", oos)
        conn.execute("UPDATE pm_models SET is_active=0 WHERE symbol=? AND horizon=?", (symbol, h))
        conn.execute(
            """INSERT INTO pm_models(version, symbol, horizon, created_at, status, regressor, classifier, artifact_path,
                   metadata_json, metrics_json, is_active) VALUES (?,?,?,?,?,?,?,?,?,?,1)""",
            (version, symbol, h, created, "ok", reg_name, clf_name, str(path.relative_to(BACKEND_DIR)).replace("\\", "/"),
             json.dumps(meta), json.dumps(summ, default=float)),
        )
    return {"status": "ok", "regressor": reg_name, "classifier": clf_name, "best_ml": ml_name,
            "val_rmse": {n: summ["regression"][n]["validation"]["rmse"] for n in REGRESSORS},
            "test_rmse": {n: summ["regression"][n]["test"]["rmse"] for n in REGRESSORS}}


# ── Inference ──────────────────────────────────────────────────────────────

def active_model(symbol: str, horizon: int) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM pm_models WHERE symbol=? AND horizon=? AND is_active=1 AND status='ok'", (symbol, horizon)).fetchone()
    return dict(row) if row else None


_artifact_cache: dict[str, dict] = {}


def load_artifact(rel_path: str) -> dict:
    path = (BACKEND_DIR / rel_path).resolve()
    if ARTIFACT_DIR.resolve() not in path.parents:
        raise RuntimeError("artifact path outside the model directory")
    if rel_path not in _artifact_cache:
        _artifact_cache[rel_path] = joblib.load(path)
    return _artifact_cache[rel_path]


def predict(symbol: str, horizon: int, store: bool = True) -> dict | None:
    model = active_model(symbol, horizon)
    if not model:
        return None
    art = load_artifact(model["artifact_path"])
    data, cols = dataset(symbol)
    if data.empty or cols != art["features"]:
        return None
    usable = data.dropna(subset=REQUIRED + ["close"])
    if usable.empty:
        return None
    latest = usable.iloc[[-1]]
    feature_date = latest.index[0]
    reg_name, clf_name, ml_name = art["names"]
    pred = float(_predict_reg(art["regressor"], latest[cols])[0])
    p_up = float(_predict_proba(art["classifier"], latest[cols])[0])
    ml_pred = float(_predict_reg(art["ml_regressor"], latest[cols])[0])
    iv = art["meta"]["live_interval"]
    rec = {
        "version": model["version"], "symbol": symbol, "horizon": horizon, "created_at": utc_now(),
        "feature_date": feature_date.strftime("%Y-%m-%d"),
        "target_date": (feature_date + timedelta(days=horizon)).strftime("%Y-%m-%d"),
        "reference_price": float(latest["close"].iloc[0]), "predicted_return": pred,
        "lower_return": pred + iv["lower_resid"], "upper_return": pred + iv["upper_resid"],
        "p_up": p_up, "regressor": reg_name, "classifier": clf_name,
        "ml_regressor": ml_name, "ml_predicted_return": ml_pred,
    }
    rec["stored"] = False
    if store:
        with get_conn() as conn:
            rec["stored"] = conn.execute(
                """INSERT OR IGNORE INTO pm_predictions(version, symbol, horizon, created_at, feature_date, target_date, reference_price,
                       predicted_return, lower_return, upper_return, p_up, regressor, classifier)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (rec["version"], symbol, horizon, rec["created_at"], rec["feature_date"], rec["target_date"], rec["reference_price"],
                 pred, rec["lower_return"], rec["upper_return"], p_up, reg_name, clf_name),
            ).rowcount == 1  # False when this forecast was already stored (idempotent re-run)
    return rec


def predict_all(trigger: str = "cli") -> dict:
    with JobRun("predict", trigger) as run:
        out = {}
        for symbol in settings.coins:
            for h in settings.pm_horizons:
                try:
                    rec = predict(symbol, h)
                    out[f"{symbol}:{h}"] = "ok" if rec else "no active model"
                    run.n_inserted += 1 if rec and rec.get("stored") else 0  # only rows actually written
                except Exception as exc:  # noqa: BLE001
                    out[f"{symbol}:{h}"] = f"error: {exc}"
        run.n_updated = realize()
        run.details = out
        return out


def realize() -> int:
    """Fills realised returns once the target day's candle is stored."""
    with get_conn() as conn:
        pending = conn.execute("SELECT id, symbol, feature_date, target_date FROM pm_predictions WHERE realized_return IS NULL").fetchall()
    updated, cache = 0, {}
    for p in pending:
        if p["symbol"] not in cache:
            cache[p["symbol"]] = candles(p["symbol"])["close"]
        close = cache[p["symbol"]]
        p0, p1 = close.get(pd.Timestamp(p["feature_date"])), close.get(pd.Timestamp(p["target_date"]))
        if p0 is not None and p1 is not None and pd.notna(p0) and pd.notna(p1):
            with get_conn() as conn:
                conn.execute("UPDATE pm_predictions SET realized_return=?, realized_at=? WHERE id=?", (float(p1 / p0 - 1), utc_now(), p["id"]))
            updated += 1
    return updated
