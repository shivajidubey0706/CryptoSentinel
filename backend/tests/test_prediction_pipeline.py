"""The whole prediction path: shipped models -> inference -> API.

A 0% forecast must come from the selection rule (no model significantly beats
"no change"), never from a broken model, a hard-coded value or a fallback.
These tests check that every shipped model still computes its own forecast,
that the stored choice follows the rule, that the API reports a baseline as
a baseline, and that a model which genuinely wins is used."""

import json

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.coins import COIN_REGISTRY
from app.services import market_store, price_models as pm, seed
from tests.conftest import patch_settings
from tests.test_price_models import _frame, _store
from tests.test_production_fixes import _new_server
from tests.test_scheduler_and_api import offline  # noqa: F401


@pytest.fixture()
def shipped(tmp_path, monkeypatch, temp_db):
    """An empty server that restored the bundle committed in backend/seed/."""
    if not (seed.SEED_DIR / "manifest.json").is_file():
        pytest.skip("no bundle in this checkout")
    patch_settings(monkeypatch, coins=tuple(COIN_REGISTRY), pm_horizons=(1, 7), auto_catch_up=False)
    _new_server(tmp_path, monkeypatch, "shipped")
    rep = seed.restore()
    assert rep["status"] == "restored", rep
    return rep


def test_every_shipped_model_computes_its_own_forecast(shipped):
    pairs = [(s, h) for s in COIN_REGISTRY for h in (1, 7)]
    assert len(pairs) == 36 and shipped["market"]["activated"] == 36
    for symbol, h in pairs:
        model = pm.active_model(symbol, h)
        assert model, (symbol, h)
        metrics = json.loads(model["metrics_json"])
        why = metrics["selection"]["regression"]
        # the stored choice follows the rule: ML only when significantly better on validation
        assert why["ml_selected"] == pm.significantly_better(why["dm_validation"]), (symbol, h)
        assert model["regressor"] == (why["best_ml"] if why["ml_selected"] else why["best_baseline"]), (symbol, h)
        rec = pm.predict(symbol, h, store=False)
        # the ML model is loaded and computes a real, finite forecast of its own
        assert rec["ml_regressor"] not in pm.BASELINES and np.isfinite(rec["ml_predicted_return"]), (symbol, h)
        if model["regressor"] == "zero":
            assert rec["predicted_return"] == 0.0, (symbol, h)
        elif model["regressor"] not in pm.BASELINES:
            assert rec["predicted_return"] == rec["ml_predicted_return"], (symbol, h)
        assert rec["lower_return"] <= rec["predicted_return"] <= rec["upper_return"], (symbol, h)
        assert 0 <= rec["p_up"] <= 1 and rec["reference_price"] > 0, (symbol, h)
    # the shipped ML models disagree with each other and with 0: inference is not constant
    ml = [pm.predict(s, h, store=False)["ml_predicted_return"] for s, h in pairs]
    assert sum(r != 0 for r in ml) >= 30 and len(set(np.round(ml, 6))) >= 30


def test_api_reports_a_selected_baseline_as_a_baseline(shipped, offline, no_rate_limit):  # noqa: F811
    import main

    with TestClient(main.app) as c:
        overview = c.get("/api/v1/predictions").json()
        assert len(overview["coins"]) == 18
        for coin in overview["coins"]:
            for h, x in coin["horizons"].items():
                assert x["available"] and x["forecast"], (coin["symbol"], h)
                if x["regressor"] == "zero":
                    f = x["forecast"]
                    assert f["predicted_return"] == 0 and f["baseline_selected"] and f["constant_forecast"]
                    assert f["direction_agrees"] is None  # 0% states no direction
                    assert f["predicted_price"] == f["reference_price"]
                    assert f["lower_price"] < f["reference_price"] < f["upper_price"]
                    # the selected model is the baseline, so its error ratio is exactly 1
                    assert x["test_rmse"] == x["test_rmse_no_change"]
        detail = c.get("/api/v1/predictions/BTC").json()["horizons"]["1"]
        if detail["model"]["regressor"] == "zero":
            assert detail["signal"]["status"] == "no_supported_signal" and "stance" not in detail["signal"]
            assert detail["model"]["best_ml_regressor"] not in pm.BASELINES
            assert detail["evaluation"]["best_ml"]["test"]["rmse"] > 0


def _predictable(n, seed_, phi=0.6, start="2022-01-01"):
    """Candles whose daily returns follow r_t = phi * r_(t-1) + noise: the
    previous day's return genuinely predicts the next one."""
    rng = np.random.default_rng(seed_)
    r = np.zeros(n)
    for t in range(1, n):
        r[t] = phi * r[t - 1] + rng.normal(0, 0.02)
    df = _frame(n, seed_, start)
    close = 100 * np.exp(np.cumsum(r))
    open_ = np.r_[close[0], close[:-1]]
    df["open"], df["close"] = open_, close
    df["high"] = np.maximum(open_, close) * 1.005
    df["low"] = np.minimum(open_, close) * 0.995
    return df


def test_a_model_that_genuinely_wins_is_used(monkeypatch, temp_db, tmp_path, offline, no_rate_limit):  # noqa: F811
    patch_settings(monkeypatch, coins=("BTC", "ETH"), pm_horizons=(1,), pm_min_train_days=250, pm_test_days=120,
                   pm_refit_every=60, ohlcv_providers=("binance",), auto_catch_up=False)
    monkeypatch.setattr(pm, "ARTIFACT_DIR", tmp_path / "data" / "models" / "price")
    monkeypatch.setattr(pm, "BACKEND_DIR", tmp_path)
    pm._artifact_cache.clear()
    day = market_store.expected_candle_day()
    start = (pd.Timestamp(day) - pd.Timedelta(days=899)).strftime("%Y-%m-%d")
    _store("BTC", _predictable(900, 1, start=start))
    _store("ETH", _predictable(900, 2, start=start))
    pm.train(trigger="test")
    model = pm.active_model("ETH", 1)
    assert model["regressor"] not in pm.BASELINES  # evidence exists, so the baseline is not kept
    rec = pm.predict("ETH", 1, store=False)
    assert rec["predicted_return"] == rec["ml_predicted_return"] != 0
    import main

    with TestClient(main.app) as c:
        f = c.get("/api/v1/predictions/ETH").json()["horizons"]["1"]["forecast"]
    assert not f["baseline_selected"] and not f["constant_forecast"] and f["predicted_return"] != 0
