"""Price-model features, target alignment, leakage, walk-forward embargo,
selection on validation only, persistence and inference. Uses a synthetic
random-walk series stored in a temporary database (tests only)."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from app.services import indicators as ti
from app.services import market_store, price_models as pm
from tests.conftest import patch_settings


def _frame(n=900, seed=1, start="2022-01-01"):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=n, freq="D", name="date")
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, n)))
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.02, n))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.02, n))
    qv = rng.uniform(1e8, 2e8, n)
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "base_volume": qv / close,
                         "quote_volume": qv, "trade_count": rng.integers(1000, 2000, n),
                         "taker_buy_quote_volume": qv * 0.5, "provider": "binance"}, index=idx)


def test_targets_are_forward_returns():
    df = _frame(100)
    t = pm.add_targets(pd.DataFrame(index=df.index), df["close"], (1, 7))
    i = 20
    assert np.isclose(t["y_1"].iloc[i], df["close"].iloc[i + 1] / df["close"].iloc[i] - 1)
    assert np.isclose(t["y_7"].iloc[i], df["close"].iloc[i + 7] / df["close"].iloc[i] - 1)
    assert t["y_7"].iloc[-7:].isna().all()


def test_features_never_use_future_candles():
    df, btc = _frame(500, 1), _frame(500, 2)
    base = pm.build_features(df, btc)
    t = 300
    df2, btc2 = df.copy(), btc.copy()
    for frame in (df2, btc2):
        frame.iloc[t + 1:, :4] *= 5
        frame.iloc[t + 1:, 5] *= 0.01
    changed = pm.build_features(df2, btc2)
    pd.testing.assert_frame_equal(base.iloc[: t + 1], changed.iloc[: t + 1])


def test_indicators_are_causal_and_bounded():
    df = _frame(400)
    ind = ti.indicator_frame(df)
    assert ind["rsi_14"].dropna().between(0, 100).all()
    df2 = df.copy(); df2.iloc[301:, 3] *= 3
    pd.testing.assert_frame_equal(ind.iloc[:301], ti.indicator_frame(df2).iloc[:301])


def test_risk_summary_max_drawdown():
    idx = pd.date_range("2024-01-01", periods=60, freq="D")
    close = pd.Series(np.r_[np.linspace(100, 200, 20), np.linspace(200, 50, 20), np.linspace(50, 120, 20)], index=idx)
    r = ti.risk_summary(pd.DataFrame({"close": close}))
    assert r["max_drawdown"] == pytest.approx(-0.75)
    assert r["max_drawdown_peak"] == "2024-01-20" and r["max_drawdown_trough"] == "2024-02-09"


def _store(symbol, df):
    rows = [{"date": d.strftime("%Y-%m-%d"), "open": r.open, "high": r.high, "low": r.low, "close": r.close,
             "base_volume": r.base_volume, "quote_volume": r.quote_volume, "trade_count": int(r.trade_count),
             "taker_buy_quote_volume": r.taker_buy_quote_volume} for d, r in df.iterrows()]
    market_store.store_candles(symbol, "binance", rows)


@pytest.fixture()
def small_settings(monkeypatch, temp_db, tmp_path):
    s = patch_settings(monkeypatch, coins=("BTC", "ETH"), pm_horizons=(1, 7), pm_min_train_days=250, pm_test_days=120,
                       pm_refit_every=60, ohlcv_providers=("binance",))
    monkeypatch.setattr(pm, "ARTIFACT_DIR", tmp_path / "models" / "price")
    monkeypatch.setattr(pm, "BACKEND_DIR", tmp_path)
    _store("BTC", _frame(900, 1))
    _store("ETH", _frame(900, 2))
    return s


def test_walk_forward_embargo_and_segments(small_settings, monkeypatch):
    data, cols = pm.dataset("ETH")
    seen = []
    real_fit = pm._fit_reg

    def spy(name, X, y, seed, horizon=1):
        if name == "ridge":
            seen.append(X.index.max())
        return real_fit(name, X, y, seed, horizon)

    monkeypatch.setattr(pm, "_fit_reg", spy)
    bt, split = pm.walk_forward(data, cols, 7, 0)
    assert not bt.empty and seen
    # refit k covers [first_oos + 60k, first_oos + 60(k+1)); its training rows must end ≥ h days before that block
    for k, train_end in enumerate(seen):
        block_start = split["first_oos"] + pd.Timedelta(days=60 * k)
        assert train_end <= block_start - pd.Timedelta(days=7)
        assert bt["date"][bt["date"] >= block_start].min() == block_start
    test = bt[bt["segment"] == "test"]
    assert test["date"].min() == split["test_start"] and test["date"].max() == split["last"]
    assert (bt[bt["segment"] == "validation"]["date"] < split["test_start"]).all()


def test_selection_ignores_test_period(small_settings):
    data, cols = pm.dataset("ETH")
    bt, _ = pm.walk_forward(data, cols, 1, 0)
    s1 = pm.summarise(bt, 1)
    bt2 = bt.copy()
    test = bt2["segment"] == "test"
    bt2.loc[test, "y_true"] = bt2.loc[test, "ridge"]  # make ridge perfect on test only
    s2 = pm.summarise(bt2, 1)
    assert s1["selected_regressor"] == s2["selected_regressor"]
    assert s1["interval"]["lower_resid"] == s2["interval"]["lower_resid"]  # interval comes from validation only


def test_train_persist_and_predict(small_settings):
    report = pm.train(trigger="test")
    assert {v["status"] for v in report["models"].values()} == {"ok"}
    model = pm.active_model("ETH", 1)
    assert model and model["is_active"] == 1
    pm._artifact_cache.clear()
    art = pm.load_artifact(model["artifact_path"])
    assert art["features"] == pm.COIN_FEATURES + pm.BTC_FEATURES
    rec = pm.predict("ETH", 1)
    last_day = market_store.candles("ETH").index.max().strftime("%Y-%m-%d")
    assert rec["feature_date"] == last_day
    assert rec["target_date"] == (date.fromisoformat(last_day) + timedelta(days=1)).isoformat()
    assert rec["lower_return"] <= rec["predicted_return"] <= rec["upper_return"] and 0 <= rec["p_up"] <= 1
    # retraining creates a new version and deactivates the old one
    v2 = pm.train(["ETH"], trigger="test")["version"]
    assert pm.active_model("ETH", 1)["version"] == v2


def test_short_history_is_skipped_honestly(temp_db, monkeypatch, tmp_path):
    patch_settings(monkeypatch, coins=("SUI",), pm_horizons=(1,), pm_min_train_days=365, pm_test_days=365, ohlcv_providers=("binance",))
    monkeypatch.setattr(pm, "ARTIFACT_DIR", tmp_path / "price")
    _store("SUI", _frame(500, 3))
    out = pm.train(["SUI"], trigger="test")
    assert out["models"]["SUI:1"]["status"] == "skipped"
    assert pm.active_model("SUI", 1) is None


def test_backtest_charges_costs(monkeypatch):
    patch_settings(monkeypatch, fee_bps=10, slippage_bps=5)
    dates = pd.date_range("2024-01-01", periods=4)
    bt = pd.DataFrame({"date": dates, "segment": "test", "y_true": [0.01, 0.01, 0.01, 0.01], "m": [1, 1, -1, 1]})
    res = pm.backtest(bt, "m")["test"]
    # positions 1,1,0,1 → 3 position changes (in, out, in) at 15 bps each
    expected = (1.01 - 0.0015) * 1.01 * (1 - 0.0015) * (1.01 - 0.0015)
    assert res["strategy"]["trades"] == 3
    assert res["strategy"]["total_return"] == pytest.approx(expected - 1, rel=1e-9)
