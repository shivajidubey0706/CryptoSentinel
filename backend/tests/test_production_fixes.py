"""Regression tests for the December 2026 production audit: stale forecasts shown
as current, one broken model failing every coin, refreshes marked done after
failing, selection leakage at the validation/test border, and servers that
start with an empty disk. Synthetic prices are used in tests only."""

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.db import get_conn, get_state, set_database_path, set_state
from app.services import http, jobs, market_store, price_models as pm, scheduler, seed
from tests.conftest import patch_settings
from tests.test_price_models import _frame, _store, small_settings  # noqa: F401
from tests.test_scheduler_and_api import offline  # noqa: F401

N = 900


def _ending(day, n=N, seed_=1):
    """A test series whose last candle is `day`."""
    return _frame(n, seed_, start=(pd.Timestamp(day) - pd.Timedelta(days=n - 1)).strftime("%Y-%m-%d"))


@pytest.fixture()
def trained(monkeypatch, temp_db, tmp_path, offline, no_rate_limit):  # noqa: F811
    """BTC and ETH with fresh candles and trained 1- and 7-day models."""
    patch_settings(monkeypatch, coins=("BTC", "ETH"), pm_horizons=(1, 7), pm_min_train_days=250, pm_test_days=120,
                   pm_refit_every=120, ohlcv_providers=("binance",))
    monkeypatch.setattr(pm, "ARTIFACT_DIR", tmp_path / "data" / "models" / "price")
    monkeypatch.setattr(pm, "BACKEND_DIR", tmp_path)
    from app.routers import system
    monkeypatch.setattr(system, "BACKEND_DIR", tmp_path)
    pm._artifact_cache.clear()
    day = market_store.expected_candle_day()
    _store("BTC", _ending(day, seed_=1))
    _store("ETH", _ending(day, seed_=2))
    pm.train(trigger="test")
    return day


@pytest.fixture()
def client(trained):
    import main

    with TestClient(main.app) as c:
        yield c


# ── Prediction API ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("h", [1, 7])
def test_current_forecast_uses_the_latest_completed_candle(client, trained, h):
    p = client.get("/api/v1/predictions/ETH").json()["horizons"][str(h)]
    f = p["forecast"]
    close = market_store.candles("ETH")["close"].iloc[-1]
    assert f["status"] == "current" and f["days_behind"] == 0 and p["problem"] is None
    assert f["feature_date"] == trained.isoformat() and f["reference_price"] == pytest.approx(close)
    assert f["target_date"] == (trained + timedelta(days=h)).isoformat()
    assert f["predicted_price"] == pytest.approx(close * (1 + f["predicted_return"]))
    assert f["lower_price"] <= f["predicted_price"] <= f["upper_price"]
    assert p["model"]["trained_through"] and p["model"]["selection_rule"]


def test_old_forecast_is_labelled_stale(client, trained):
    with get_conn() as conn:
        conn.execute("DELETE FROM ohlcv_daily WHERE date > ?", ((trained - timedelta(days=5)).isoformat(),))
    f = client.get("/api/v1/predictions/BTC").json()["horizons"]["1"]["forecast"]
    assert f["status"] == "stale" and f["days_behind"] == 5 and f["expected_feature_date"] == trained.isoformat()


def test_missing_artefact_does_not_fail_other_coins(client, tmp_path):
    (tmp_path / pm.active_model("ETH", 1)["artifact_path"]).unlink()
    pm._artifact_cache.clear()
    r = client.get("/api/v1/predictions")
    assert r.status_code == 200
    coins = {c["symbol"]: c["horizons"] for c in r.json()["coins"]}
    assert coins["BTC"]["1"]["forecast"] and coins["ETH"]["7"]["forecast"]
    assert coins["ETH"]["1"]["forecast"] is None and "missing" in coins["ETH"]["1"]["reason"]
    d = client.get("/api/v1/predictions/ETH")
    assert d.status_code == 200 and "missing" in d.json()["horizons"]["1"]["problem"]
    assert client.get("/api/v1/data-status").json()["price_models"]["status"]["artefacts_present"] == 3


def test_corrupt_artefact_is_reported_without_internals(client, tmp_path):
    path = tmp_path / pm.active_model("BTC", 1)["artifact_path"]
    path.write_bytes(b"not a model")
    pm._artifact_cache.clear()
    h = client.get("/api/v1/predictions/BTC").json()["horizons"]["1"]
    assert h["forecast"] is None and "could not be loaded" in h["problem"] and str(tmp_path) not in h["problem"]


def test_feature_mismatch_is_explained(trained):
    with get_conn() as conn:
        conn.execute("DELETE FROM ohlcv_daily WHERE symbol='BTC'")
    with pytest.raises(pm.ModelUnavailable, match="inputs differ"):
        pm.predict("ETH", 1)


def test_inference_sees_new_candles_despite_the_cache(trained):
    before = pm.predict("ETH", 1, store=False)
    nxt = trained + timedelta(days=1)
    row = _frame(1, 9, start=nxt.isoformat())
    _store("ETH", row)
    after = pm.predict("ETH", 1, store=False)
    assert before["feature_date"] == trained.isoformat() and after["feature_date"] == nxt.isoformat()
    assert after["reference_price"] == pytest.approx(row["close"].iloc[0])


def test_track_record_counts_each_day_once(client, trained):
    pm.predict("BTC", 1)
    old = (trained - timedelta(days=3)).isoformat()
    with get_conn() as conn:
        for version, pred in (("v-old", 0.5), ("v-new", 0.01)):
            conn.execute("""INSERT INTO pm_predictions(version, symbol, horizon, created_at, feature_date, target_date, reference_price,
                            predicted_return, lower_return, upper_return, p_up, regressor, realized_return)
                            VALUES (?, 'BTC', 1, ?, ?, ?, 100, ?, -1, 1, .5, 'zero', 0.02)""",
                         (version, "2026-01-0%dT00:00:00Z" % (1 if version == "v-old" else 2), old, trained.isoformat(), pred))
    track = client.get("/api/v1/predictions/BTC").json()["horizons"]["1"]["live_track_record"]
    assert track["n"] == 1 and track["mae"] == pytest.approx(0.01)


# ── Evaluation ─────────────────────────────────────────────────────────────

def test_validation_targets_never_reach_into_the_test_period(small_settings):  # noqa: F811
    data, cols = pm.dataset("ETH")
    for h in (1, 7):
        bt, split = pm.walk_forward(data, cols, h, 0)
        last_val = bt.loc[bt["segment"] == "validation", "date"].max()
        assert last_val + pd.Timedelta(days=h) < split["test_start"]
        assert bt.loc[bt["segment"] == "test", "date"].min() == split["test_start"]


def test_ml_is_selected_only_when_significantly_better():
    rng = np.random.default_rng(0)
    base = rng.normal(0, 1, 600)
    lucky = base * 0.9999                                  # lower error, but not meaningfully
    lucky[::2] = base[::2] * 1.0001
    lucky[0] = 0
    errors = {"zero": base, "hist_mean": base * 1.01, "ridge": lucky, "hgb": base * 1.2}
    name, why = pm.select(errors, 1)
    assert np.mean(lucky**2) < np.mean(base**2) and name == "zero" and not why["ml_selected"]
    name, why = pm.select(errors | {"ridge": base * 0.8}, 1)
    assert name == "ridge" and why["ml_selected"] and why["dm_validation"]["p_value"] < pm.SELECTION_ALPHA


def test_added_metrics_are_correct():
    y, p = np.array([0.1, -0.1, 0.1, -0.1]), np.array([0.9, 0.8, 0.2, 0.1])
    m = pm._clf_metrics(y, p)
    assert m["f1_up"] == pytest.approx(0.5) and m["precision_up"] == 0.5 and m["recall_up"] == 0.5
    assert sum(b["n"] for b in m["calibration"]) == 4 and 0 <= m["ece"] <= 1
    # predicted 110 vs actual 100 (from a reference of 100) is a 10% price error
    assert pm._price_mape(np.array([0.0]), np.array([0.1])) == pytest.approx(0.1)


# ── Daily refresh ──────────────────────────────────────────────────────────

def test_expected_candle_day_waits_for_the_refresh_time(monkeypatch):
    patch_settings(monkeypatch, daily_refresh_utc="00:15")
    assert market_store.expected_candle_day(datetime(2026, 12, 17, 0, 5, tzinfo=timezone.utc)).isoformat() == "2026-12-15"
    assert market_store.expected_candle_day(datetime(2026, 12, 17, 0, 15, tzinfo=timezone.utc)).isoformat() == "2026-12-16"


def test_failed_refresh_is_recorded_and_retried(trained, monkeypatch):
    def down(*_a):
        raise http.ProviderError("offline")

    with get_conn() as conn:
        conn.execute("DELETE FROM ohlcv_daily WHERE date = ?", (trained.isoformat(),))
    monkeypatch.setitem(market_store.FETCH, "binance", down)
    scheduler.daily_refresh(trigger="test")
    state = json.loads(get_state("last_daily_refresh"))
    assert state["status"] == "error"
    at = datetime.fromisoformat(state["at"].replace("Z", "+00:00")).replace(hour=12)
    set_state("last_daily_refresh", json.dumps(state | {"at": at.isoformat(), "day": at.date().isoformat()}))
    assert not scheduler._due_daily(at + timedelta(minutes=5))     # no hammering
    assert scheduler._due_daily(at + timedelta(minutes=31))        # but not given up for the day either
    set_state("last_daily_refresh", json.dumps({"at": at.isoformat(), "day": at.date().isoformat(), "status": "ok"}))
    assert not scheduler._due_daily(at + timedelta(hours=5))


def test_weekly_training_does_not_depend_on_the_daily_run(temp_db, monkeypatch, offline):  # noqa: F811
    patch_settings(monkeypatch, weekly_train_weekday=6, daily_refresh_utc="00:15")
    sunday = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
    set_state("last_daily_refresh", json.dumps({"at": sunday.isoformat(), "day": "2026-12-20", "status": "ok"}))  # done, then restart
    ran = []
    monkeypatch.setattr(scheduler, "weekly_train", lambda trigger: ran.append(trigger))
    assert "weekly_train" in scheduler.tick(sunday) and ran == ["scheduler"]
    assert not scheduler._due_weekly(sunday - timedelta(days=1))


def test_lease_is_renewed_during_long_jobs(temp_db, monkeypatch):
    monkeypatch.setattr(scheduler, "LEASE_SECONDS", 0.6)
    assert scheduler._acquire_lease()
    first = json.loads(get_state(scheduler.LEASE_KEY))["expires"]
    with scheduler._keep_lease():
        time.sleep(1.0)
        assert json.loads(get_state(scheduler.LEASE_KEY))["expires"] > first
        monkeypatch.setattr(scheduler, "_holder", "other:1")
        assert scheduler.lease_held_elsewhere() is True


def test_catch_up_runs_once_and_only_when_behind(trained, monkeypatch):
    patch_settings(monkeypatch, auto_catch_up=True)
    monkeypatch.setattr(scheduler, "_last_catch_up", -1e9)
    ran = []
    monkeypatch.setattr(scheduler, "daily_refresh", lambda trigger: ran.append(trigger))
    assert scheduler.catch_up_in_background() is False            # up to date
    with get_conn() as conn:
        conn.execute("DELETE FROM ohlcv_daily WHERE date = ? AND symbol='ETH'", (trained.isoformat(),))
    assert scheduler.catch_up_in_background() is True
    assert scheduler.catch_up_in_background() is False            # throttled
    deadline = time.time() + 5
    while not ran and time.time() < deadline:
        time.sleep(0.02)
    assert ran == ["catch-up"]


def test_abandoned_runs_are_closed(temp_db):
    with get_conn() as conn:
        conn.execute("INSERT INTO job_runs(job, trigger, started_at, status) VALUES ('daily_refresh','api','2026-01-01T00:00:00Z','running')")
    with jobs.JobRun("quotes", "test"):
        assert jobs.close_abandoned_runs() == 1                   # the run in progress is left alone
    assert {r["job"]: r["status"] for r in jobs.recent_runs()} == {"daily_refresh": "error", "quotes": "ok"}


# ── Seed bundle ────────────────────────────────────────────────────────────

@pytest.fixture()
def bundle(trained, tmp_path):
    pm.predict_all(trigger="test")
    with get_conn() as conn:
        conn.execute("INSERT INTO users(email, password_hash, created_at) VALUES ('private@example.com','h','2026-01-01T00:00:00Z')")
    out = tmp_path / "seed"
    seed.export(seed_dir=out)
    return out


def _new_server(tmp_path, monkeypatch, name="fresh"):
    """An empty disk: new database, no model files."""
    set_database_path(tmp_path / name / "app.db")
    monkeypatch.setattr(pm, "BACKEND_DIR", tmp_path / name)
    monkeypatch.setattr(pm, "ARTIFACT_DIR", tmp_path / name / "data" / "models" / "price")
    pm._artifact_cache.clear()


def test_empty_server_serves_predictions_after_restore(bundle, tmp_path, monkeypatch, trained):
    old = pm.predict("ETH", 7, store=False)
    _new_server(tmp_path, monkeypatch)
    assert pm.active_model("ETH", 7) is None
    rep = seed.restore(bundle)
    assert rep["status"] == "restored" and rep["market"]["activated"] == 4 and rep["market"]["ohlcv_daily"] == 2 * N
    new = pm.predict("ETH", 7)
    assert new["predicted_return"] == old["predicted_return"] and new["reference_price"] == old["reference_price"]
    import main
    with TestClient(main.app) as c:
        assert c.get("/api/v1/ready").json()["active_price_models"] == 4
        assert c.get("/api/v1/predictions/ETH").json()["horizons"]["1"]["forecast"]["status"] == "current"
        assert c.get("/api/v1/price-models/ETH/oos", params={"segment": "test"}).json()["rows"]
    assert seed.restore(bundle)["status"] == "already_restored"


def test_bundle_never_contains_private_tables(bundle, tmp_path):
    import gzip
    for name in ("market.sqlite.gz", "research.sqlite.gz"):
        raw = gzip.decompress((bundle / name).read_bytes())
        assert b"private@example.com" not in raw
        db = tmp_path / f"{name}.db"
        db.write_bytes(raw)
        conn = sqlite3.connect(db)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        conn.close()
        assert tables and not tables & {"users", "sessions", "password_resets", "watchlist", "user_preferences", "job_runs"}


def test_restore_keeps_newer_models_and_existing_rows(bundle, trained):
    newer = pm.train(["ETH"], trigger="test")["version"]
    with get_conn() as conn:
        conn.execute("UPDATE pm_models SET created_at='2099-01-01T00:00:00Z' WHERE version=?", (newer,))
        conn.execute("UPDATE ohlcv_daily SET close=close*1.0001, high=high*1.0001 WHERE symbol='BTC' AND date=?", (trained.isoformat(),))
        kept = conn.execute("SELECT close FROM ohlcv_daily WHERE symbol='BTC' AND date=?", (trained.isoformat(),)).fetchone()[0]
        n = conn.execute("SELECT COUNT(*) FROM pm_predictions").fetchone()[0]
    assert seed.restore(bundle)["market"]["activated"] == 0
    assert pm.active_model("ETH", 1)["version"] == newer
    with get_conn() as conn:
        assert conn.execute("SELECT close FROM ohlcv_daily WHERE symbol='BTC' AND date=?", (trained.isoformat(),)).fetchone()[0] == kept
        assert conn.execute("SELECT COUNT(*) FROM pm_predictions").fetchone()[0] == n
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 1


def test_tampered_or_incompatible_bundle_is_refused(bundle, tmp_path, monkeypatch):
    _new_server(tmp_path, monkeypatch)
    victim = next((bundle / "models").rglob("*.joblib"))
    original = victim.read_bytes()
    victim.write_bytes(original + b"x")
    assert seed.restore(bundle)["status"] == "corrupt" and pm.active_model("BTC", 1) is None
    victim.write_bytes(original)
    manifest = json.loads((bundle / "manifest.json").read_text())
    (bundle / "manifest.json").write_text(json.dumps(manifest | {"sklearn": "0.1.0"}))
    assert seed.restore(bundle)["status"] == "incompatible"
    assert seed.restore(tmp_path / "nowhere")["status"] == "no_bundle"


def test_committed_bundle_is_intact_and_loadable(tmp_path, monkeypatch, temp_db):
    """The bundle in the repository must work with the pinned requirements."""
    if not (seed.SEED_DIR / "manifest.json").is_file():
        pytest.skip("no bundle in this checkout")
    _new_server(tmp_path, monkeypatch, "committed")
    rep = seed.restore()
    assert rep["status"] == "restored", rep
    for symbol in ("BTC", "ETH"):
        for h in (1, 7):
            rec = pm.predict(symbol, h, store=False)
            assert rec and np.isfinite(rec["predicted_return"]) and rec["reference_price"] > 0


def test_bundle_was_trained_with_the_current_rules():
    """A bundle made by older code would silently bring back its old selection rules."""
    import json

    from app.services import price_models, seed

    assert json.loads((seed.SEED_DIR / "manifest.json").read_text())["model_code_version"] == price_models.CODE_VERSION
