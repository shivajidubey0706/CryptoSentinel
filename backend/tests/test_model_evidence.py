"""Rules that keep weak results from looking strong: default forecast, 7-day
tuning, evidence checks and the API fields that explain a forecast."""

import copy

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.db import get_conn
from app.routers.predictions import _explain, signal
from app.services import price_models as pm
from tests.test_price_models import small_settings  # noqa: F401

STRONG = {
    "dm_best_ml_vs_zero_validation": {"p_value": 0.01, "stat": -2.5}, "dm_best_ml_vs_zero_test": {"p_value": 0.01, "stat": -2.5},
    "backtest": {"test": {"strategy": {"sharpe": 1.2, "total_return": 0.3}, "buy_and_hold": {"sharpe": 0.5, "total_return": 0.1}}}}


def test_historical_mean_needs_significant_evidence():
    rng = np.random.default_rng(1)
    y = rng.normal(0.0005, 0.03, 2000)
    tiny = float(np.mean(y))  # in-sample mean: always a slightly lower error
    e = {"zero": y, "hist_mean": y - tiny, "ridge": y * 1.1, "hgb": y * 1.2}
    assert np.mean(e["hist_mean"] ** 2) < np.mean(e["zero"] ** 2)
    name, why = pm.select(e, 1)
    assert name == "zero" and why["dm_other_baselines"]["hist_mean"]["p_value"] > 0.05
    y = rng.normal(0.02, 0.03, 2000)  # a real drift
    assert pm.select({"zero": y, "hist_mean": y - 0.02, "ridge": y * 1.1, "hgb": y * 1.2}, 1)[0] == "hist_mean"


def test_ml_must_beat_a_baseline_that_replaced_the_default():
    y = np.random.default_rng(2).normal(0.02, 0.03, 2000)
    e = {"zero": y, "hist_mean": y - 0.02, "ridge": y - 0.019, "hgb": y * 1.2}  # far better than zero, not better than the mean
    name, why = pm.select(e, 1)
    assert name == "hist_mean" and not why["ml_selected"]


def test_significance_needs_direction_and_a_p_value():
    assert pm.significantly_better({"p_value": 0.01, "stat": -3.0})
    for dm in (None, {}, {"p_value": None, "stat": None}, {"p_value": 0.01, "stat": 3.0}, {"p_value": 0.2, "stat": -1.3}):
        assert pm.significantly_better(dm) is False


def test_seven_day_ridge_shrinks_pure_noise():
    """On unpredictable prices the right 7-day forecast is nearly constant.
    Leave-one-out tuning is fooled by the overlapping targets."""
    from sklearn.linear_model import RidgeCV
    rng = np.random.default_rng(3)
    r = pd.Series(rng.normal(0, 0.03, 1500))
    X = pd.DataFrame({f"x{n}": r.rolling(n).sum() for n in (5, 10, 20, 30, 60, 90)} | {"z": pd.Series(rng.normal(size=1500)).cumsum()})
    y = r.rolling(7).sum().shift(-7)
    ok = X.notna().all(axis=1) & y.notna()
    new = pm.make_regressor("ridge", 0, 7).fit(X[ok], y[ok])
    old = pm._linear(RidgeCV(alphas=np.logspace(-1, 4, 30))).fit(X[ok], y[ok])
    assert new["model"].alpha_ > 10 * old["model"].alpha_
    assert new.predict(X[ok]).std() < old.predict(X[ok]).std()


def test_tuning_folds_leave_a_gap_of_one_horizon():
    cv = pm.make_regressor("ridge", 0, 7)["model"].cv
    for train, test in cv.split(np.zeros((400, 1))):
        assert test.min() - train.max() > 7  # last training target is known before the fold starts
    assert pm.make_regressor("ridge", 0, 1)["model"].cv is None  # one-day targets do not overlap
    assert pm.make_regressor("hgb", 0, 7).min_samples_leaf > pm.make_regressor("hgb", 0, 1).min_samples_leaf


def test_every_evidence_check_is_required():
    assert signal(STRONG, 0.01)["status"] == "research_signal"
    lost = copy.deepcopy(STRONG)
    lost["backtest"]["test"] = {"strategy": {"sharpe": -0.4, "total_return": -0.158}, "buy_and_hold": {"sharpe": -1.1, "total_return": -0.54}}
    s = signal(lost, 0.01)  # lost less than holding, but still lost money
    assert s["checks"]["backtest_beats_buy_and_hold_on_test"] and not s["checks"]["backtest_beats_cash_on_test"]
    assert s["status"] == "no_supported_signal"
    stored_before = {k: v for k, v in STRONG.items() if k != "dm_best_ml_vs_zero_validation"} | {"beats_zero_on_validation": True}
    assert signal(stored_before, 0.01)["status"] == "no_supported_signal"


def test_forecast_explains_itself():
    f = _explain(0.0014, 0.493, "hist_mean")
    assert f["constant_forecast"] and f["direction_agrees"] is False and "until the next retraining" in f["status_note"]
    assert _explain(0.0, 0.49, "zero")["direction_agrees"] is None
    f = _explain(0.01, 0.6, "ridge")
    assert not f["constant_forecast"] and f["direction_agrees"] and "retraining" not in f["status_note"]


def test_live_coverage_uses_only_known_errors():
    days = pd.date_range("2024-01-01", periods=500)
    bt = pd.DataFrame({"date": days, "y_true": np.random.default_rng(4).normal(0, 1, 500), "zero": 0.0,
                       "segment": ["validation"] * 400 + ["test"] * 100})
    base = pm.live_style_coverage(bt, "zero", 7)
    assert 0.65 < base < 0.95
    bt.loc[bt.index[-1], "y_true"] = 1e9  # the last outcome is unknown to every earlier day
    changed = pm.live_style_coverage(bt, "zero", 7)
    assert abs(changed - base) <= 0.011


@pytest.fixture()
def api(small_settings):  # noqa: F811
    import main
    pm.train(trigger="test")
    with TestClient(main.app) as c:  # runs start-up, so the data gate opens
        yield c


def test_api_fields_and_history(api):
    h = api.get("/api/v1/predictions/BTC").json()["horizons"]["7"]
    f = h["forecast"]
    assert f["constant_forecast"] == (f["regressor"] in pm.BASELINES) and "status_note" in f
    assert 0 <= h["evaluation"]["interval"]["live_test_coverage"] <= 1
    rows = api.get("/api/v1/price-models/BTC/oos", params={"horizon": 7, "segment": "test"}).json()["rows"]
    assert all((pd.Timestamp(r["target_date"]) - pd.Timestamp(r["date"])).days == 7 for r in rows)
    closes = pm.candles("BTC")["close"]
    r = rows[5]
    assert r["actual"] == pytest.approx(closes[r["target_date"]] / closes[r["date"]] - 1)
    with get_conn() as conn:  # an older model's forecast of the same day, and one stored after its outcome was known
        for version, day, target, made in (("v-old", f["feature_date"], f["target_date"], "2020-01-01T00:00:00Z"),
                                           ("v-old", "2022-01-03", "2022-01-10", "2022-01-11T00:00:05Z"),
                                           ("v-old", "2022-01-02", "2022-01-09", "2022-01-03T00:00:05Z")):
            conn.execute("""INSERT INTO pm_predictions(version, symbol, horizon, created_at, feature_date, target_date, reference_price, predicted_return,
                            lower_return, upper_return, p_up, regressor, realized_return) VALUES (?, 'BTC', 7, ?, ?, ?, 100, 0, -1, 1, .5, 'zero', ?)""",
                         (version, made, day, target, None if day == f["feature_date"] else 0.02))
    h = api.get("/api/v1/predictions/BTC").json()["horizons"]["7"]
    days = [x["feature_date"] for x in h["history"]]
    assert len(days) == len(set(days)) == 3 and h["history"][0]["version"] != "v-old"
    # the test prices end in the past, so a forecast stored today is late as well
    assert [x["made_before_outcome"] for x in h["history"]] == [False, False, True] and h["live_track_record"]["n"] == 1
