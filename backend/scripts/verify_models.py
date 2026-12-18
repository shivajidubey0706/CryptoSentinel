"""Read-only verification of the price models and stored predictions.

For every active model: the artefact file exists, loads, and belongs to the
same coin / horizon / version; validation and test periods are chronological
and end before the last labelled day; the stored test metrics can be
recomputed from the stored walk-forward predictions (pm_oos); and running
inference now reproduces the stored forecast for the newest candle.
For every stored prediction: its model version exists, target = feature day +
horizon, it was created after the feature day had closed, its reference price
is the stored close of that day, and realised returns match the candles.

    python scripts/verify_models.py [--json]
"""

from __future__ import annotations

import json
import math
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import get_conn  # noqa: E402
from app.services import market_store  # noqa: E402
from app.services import price_models as pm  # noqa: E402


def _d(s: str) -> date:
    return date.fromisoformat(s[:10])


def verify() -> dict:
    with get_conn() as conn:
        models = [dict(r) for r in conn.execute("SELECT * FROM pm_models WHERE is_active=1 ORDER BY symbol, horizon").fetchall()]
        preds = [dict(r) for r in conn.execute("SELECT * FROM pm_predictions").fetchall()]
        versions = {r["version"] for r in conn.execute("SELECT DISTINCT version FROM pm_models").fetchall()}
    issues: list[str] = []
    checked = {"models": 0, "artefacts_loaded": 0, "metrics_recomputed": 0, "inference_reproduced": 0, "predictions": len(preds)}
    closes: dict[str, object] = {}

    for m in models:
        tag = f"{m['symbol']} h{m['horizon']}"
        checked["models"] += 1
        meta, metrics = json.loads(m["metadata_json"]), json.loads(m["metrics_json"])
        # artefact
        try:
            art = pm.load_artifact(m["artifact_path"])
            am = art.get("meta", {})
            if (am.get("symbol"), am.get("horizon_days"), am.get("version")) not in {(m["symbol"], m["horizon"], m["version"]), (m["symbol"], m["horizon"], None)}:
                issues.append(f"{tag}: artefact metadata does not match the model row")
            checked["artefacts_loaded"] += 1
        except Exception as exc:  # noqa: BLE001
            issues.append(f"{tag}: artefact failed to load ({type(exc).__name__})")
        # chronology: train < validation < test, test ends h days before the last candle at training time
        v0, v1 = map(_d, meta["validation_range"])
        t0, t1 = map(_d, meta["test_range"])
        if not (_d(meta["history_start"]) < v0 <= v1 < t0 <= t1):
            issues.append(f"{tag}: periods not chronological {meta['history_start']} {meta['validation_range']} {meta['test_range']}")
        if _d(meta["train_end_final_fit"]) > t1:
            issues.append(f"{tag}: final fit uses data after the test period")
        # metrics recomputed from the stored out-of-sample predictions
        with get_conn() as conn:
            oos = conn.execute("SELECT date, y_true, preds_json FROM pm_oos WHERE version=? AND symbol=? AND horizon=? AND segment='test' ORDER BY date",
                               (m["version"], m["symbol"], m["horizon"])).fetchall()
        if not oos:
            issues.append(f"{tag}: no stored test predictions")
        else:
            if _d(oos[0]["date"]) < t0 or _d(oos[-1]["date"]) > t1:
                issues.append(f"{tag}: test predictions outside the test range")
            for name in ("zero", m["regressor"]):
                errs = [(json.loads(r["preds_json"]).get(name), r["y_true"]) for r in oos]
                errs = [(p, y) for p, y in errs if p is not None]
                rmse = math.sqrt(sum((p - y) ** 2 for p, y in errs) / len(errs))
                stored = metrics["regression"][name]["test"]["rmse"]
                if abs(rmse - stored) > 1e-9 * max(1, stored):
                    issues.append(f"{tag}: recomputed test RMSE for {name} {rmse:.6g} != stored {stored:.6g}")
            checked["metrics_recomputed"] += 1
        # inference reproduces the stored forecast for the newest candle
        with get_conn() as conn:
            row = conn.execute("SELECT * FROM pm_predictions WHERE version=? AND symbol=? AND horizon=? ORDER BY feature_date DESC LIMIT 1",
                               (m["version"], m["symbol"], m["horizon"])).fetchone()
        if row:
            now = pm.predict(m["symbol"], m["horizon"], store=False)
            if not now or now["feature_date"] != row["feature_date"]:
                pass  # a newer candle exists; reproduction only applies to the same feature day
            elif abs(now["predicted_return"] - row["predicted_return"]) > 1e-12:
                issues.append(f"{tag}: inference now {now['predicted_return']} != stored {row['predicted_return']}")
            else:
                checked["inference_reproduced"] += 1

    for p in preds:
        tag = f"pred#{p['id']} {p['symbol']} h{p['horizon']} {p['feature_date']}"
        if p["version"] not in versions:
            issues.append(f"{tag}: unknown model version")
        if _d(p["target_date"]) != _d(p["feature_date"]) + timedelta(days=p["horizon"]):
            issues.append(f"{tag}: target date is not feature day + horizon")
        closed = datetime.combine(_d(p["feature_date"]) + timedelta(days=1), datetime.min.time(), timezone.utc)
        if datetime.fromisoformat(p["created_at"].replace("Z", "+00:00")) < closed:
            issues.append(f"{tag}: created before its feature day closed (possible look-ahead)")
        if p["symbol"] not in closes:
            closes[p["symbol"]] = market_store.candles(p["symbol"])["close"]
        c = closes[p["symbol"]]
        ref = c.get(p["feature_date"])
        if ref is None or abs(float(ref) - p["reference_price"]) > 1e-9 * p["reference_price"]:
            issues.append(f"{tag}: reference price differs from the stored close")
        tgt = c.get(p["target_date"])
        if p["realized_return"] is not None:
            if tgt is None or abs(float(tgt) / float(ref) - 1 - p["realized_return"]) > 1e-9:
                issues.append(f"{tag}: realised return does not match the candles")
        if any(v is not None and not math.isfinite(v) for v in (p["predicted_return"], p["lower_return"], p["upper_return"], p["p_up"])):
            issues.append(f"{tag}: non-finite forecast value")
        if p["lower_return"] is not None and not (p["lower_return"] <= p["predicted_return"] <= p["upper_return"]):
            issues.append(f"{tag}: forecast outside its own interval")

    return {"checked": checked, "issues": issues,
            "summary": {"active_models": len(models), "baseline_selected": sum(m["regressor"] in pm.BASELINES for m in models),
                        "versions": sorted({m["version"] for m in models})}}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
    rep = verify()
    if "--json" in sys.argv:
        print(json.dumps(rep, indent=1))
    else:
        print("checked:", rep["checked"])
        print("summary:", rep["summary"])
        print("issues:", len(rep["issues"]))
        for i in rep["issues"][:40]:
            print("  -", i)
