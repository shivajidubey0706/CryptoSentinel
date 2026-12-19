"""Seed bundle: lets a server with an empty disk start with real data.

Some hosts (Render's free plan, for example) wipe the disk on every restart
and every sleep. Without this, each start began with no candles and no trained
models, so every prediction page was empty. The bundle in backend/seed/ holds
real provider candles, the trained price models with their evaluation, the
stored predictions and the (historical) sentiment study. On start-up it fills
what is missing; the daily catch-up then adds the newest candles.

Rules
- Only the tables listed here are ever exported. Accounts, sessions, watchlists
  and password resets are private and never leave the live database.
- Restoring only adds rows (INSERT OR IGNORE). Existing rows always win.
- A seed model becomes active only where no active model exists or the active
  one is older, so a server that retrains itself is never rolled back.
- Every file is checked against the SHA-256 in manifest.json before use.
- This is not a replacement for a persistent disk: anything written after the
  bundle was made (accounts, newer predictions) is still lost on such hosts.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import shutil
import sqlite3
import tempfile
from pathlib import Path

import sklearn

from app.config import BACKEND_DIR
from app.db import database_path, get_conn, get_state, set_state, utc_now
from app.services import price_models as pm

log = logging.getLogger("cryptosentinel.seed")

SEED_DIR = BACKEND_DIR / "seed"
MARKET_TABLES = ("ohlcv_daily", "pm_models", "pm_oos", "pm_predictions")
# The study in two files: the historical dataset never changes, so only the
# small second file is rewritten when a new bundle is made.
_SAMPLE = "SELECT id FROM live.text_records WHERE source='cryptopanic_sample'"
_RUN = "(SELECT run_id FROM live.model_runs WHERE status='completed' ORDER BY created_at DESC LIMIT 1)"
RESEARCH_TABLES = {
    "market_prices": "1", "text_records": f"o.id IN ({_SAMPLE})", "text_assets": f"o.text_id IN ({_SAMPLE})",
    "sentiment_scores": f"o.text_id IN ({_SAMPLE})", "sentiment_engine_evaluations": "1"}
RESEARCH_LIVE_TABLES = {
    "text_records": f"o.id NOT IN ({_SAMPLE})", "text_assets": f"o.text_id NOT IN ({_SAMPLE})",
    "sentiment_scores": f"o.text_id NOT IN ({_SAMPLE})", "text_coverage": "1", "daily_sentiment": "1",
    "feature_snapshots": f"o.run_id={_RUN}", "model_runs": f"o.run_id={_RUN}", "model_evaluations": f"o.run_id={_RUN}",
    "backtest_predictions": f"o.run_id={_RUN}", "forecasts": "1"}
RESEARCH_STATE = ("selected_sentiment_engine", "sentiment_engine_selection", "crypto_lr_meta", "pipeline_status")
STATE_KEY = "seed_restored"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sklearn_minor(version: str) -> str:
    return ".".join(version.split(".")[:2])


# ── Export ─────────────────────────────────────────────────────────────────

def _dump(out: Path, tables: dict[str, str] | tuple[str, ...], state_keys: tuple[str, ...] = ()) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "seed.sqlite"
        conn = sqlite3.connect(db)
        conn.execute("ATTACH DATABASE ? AS live", (str(database_path()),))
        for t in tables:
            where = f" WHERE {tables[t]}" if isinstance(tables, dict) else ""
            if t == "pm_oos":  # only the active models' evaluation is shown
                where = (" WHERE EXISTS (SELECT 1 FROM live.pm_models m WHERE m.version=o.version AND m.symbol=o.symbol "
                         "AND m.horizon=o.horizon AND m.is_active=1)")
            conn.execute(f"CREATE TABLE {t} AS SELECT * FROM live.{t} o{where}")
        marks = ",".join("?" * len(state_keys))
        conn.execute(f"CREATE TABLE app_state AS SELECT * FROM live.app_state WHERE key IN ({marks})", state_keys)
        conn.commit()
        conn.execute("DETACH DATABASE live")
        conn.execute("VACUUM")
        conn.close()
        # mtime=0 and no name: the same data always gives the same file
        with open(out, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=9, mtime=0, filename="") as gz:
            gz.write(db.read_bytes())


def export(research: bool = False, seed_dir: Path | None = None) -> dict:
    """Writes the bundle from the current database. The historical dataset is
    only rewritten on request."""
    seed_dir = seed_dir or SEED_DIR
    with get_conn() as conn:
        active = [dict(r) for r in conn.execute(
            "SELECT version, symbol, horizon, artifact_path, created_at FROM pm_models WHERE is_active=1 AND status='ok'").fetchall()]
        last_day = conn.execute("SELECT MAX(date) AS d FROM ohlcv_daily").fetchone()["d"]
    if not active or not last_day:
        raise RuntimeError("nothing to export: backfill the candles and train the price models first")
    missing = [a["artifact_path"] for a in active if not (pm.BACKEND_DIR / a["artifact_path"]).is_file()]
    if missing:
        raise RuntimeError(f"active models without a file: {', '.join(missing)}")
    models = seed_dir / "models"
    if models.exists():
        shutil.rmtree(models)  # generated files only; rewritten just below
    models.mkdir(parents=True)
    for a in active:
        src = (pm.BACKEND_DIR / a["artifact_path"]).resolve()
        dst = models / src.relative_to(pm.ARTIFACT_DIR.resolve())
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    _dump(seed_dir / "market.sqlite.gz", MARKET_TABLES)
    if research or not (seed_dir / "research.sqlite.gz").is_file():
        _dump(seed_dir / "research.sqlite.gz", RESEARCH_TABLES, RESEARCH_STATE)
    _dump(seed_dir / "research_live.sqlite.gz", RESEARCH_LIVE_TABLES)
    files = {p.relative_to(seed_dir).as_posix(): _sha256(p)
             for p in sorted(seed_dir.rglob("*")) if p.is_file() and p.suffix in {".gz", ".joblib"}}
    manifest = {"created_at": utc_now(), "candles_through": last_day, "models": len(active),
                "model_code_version": pm.CODE_VERSION, "sklearn": sklearn.__version__, "files": files}
    (seed_dir / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    return {k: v for k, v in manifest.items() if k != "files"}


# ── Restore ────────────────────────────────────────────────────────────────

def _copy_tables(gz_path: Path, tables) -> dict[str, int]:
    """Adds the bundle's rows that the live database does not have yet."""
    added = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        src = Path(tmp) / "seed.sqlite"
        with gzip.open(gz_path, "rb") as f, open(src, "wb") as out:
            shutil.copyfileobj(f, out)
        conn = sqlite3.connect(database_path(), timeout=30)
        try:
            conn.execute("ATTACH DATABASE ? AS seed", (str(src),))
            with conn:  # one transaction: either the whole part is restored or none of it
                for t in tables:
                    skip = {"id"}  # ids are local to one database
                    live = {r[1] for r in conn.execute(f"PRAGMA main.table_info({t})")}
                    cols = [r[1] for r in conn.execute(f"PRAGMA seed.table_info({t})") if r[1] in live - skip]
                    # models arrive inactive; _activate decides below
                    select = ["0" if t == "pm_models" and c == "is_active" else c for c in cols]
                    if t in ("text_assets", "sentiment_scores"):  # point to the same text by its content, not by its id
                        others = [c for c in cols if c != "text_id"]
                        added[t] = conn.execute(
                            f"""INSERT OR IGNORE INTO main.{t} (text_id, {', '.join(others)})
                                SELECT m.id, {', '.join('x.' + c for c in others)} FROM seed.{t} x
                                JOIN seed.text_records r ON r.id = x.text_id
                                JOIN main.text_records m ON m.content_hash = r.content_hash""").rowcount
                        continue
                    added[t] = conn.execute(
                        f"INSERT OR IGNORE INTO main.{t} ({', '.join(cols)}) SELECT {', '.join(select)} FROM seed.{t}").rowcount
                conn.execute("INSERT OR IGNORE INTO main.app_state(key, value) SELECT key, value FROM seed.app_state")
                if "pm_models" in tables:
                    seeded = conn.execute("SELECT version, symbol, horizon, created_at FROM seed.pm_models WHERE is_active=1").fetchall()
                    added["activated"] = sum(_activate(conn, *row) for row in seeded)
        finally:
            conn.close()
    return added


def _activate(conn: sqlite3.Connection, version: str, symbol: str, horizon: int, created_at: str) -> int:
    cur = conn.execute("SELECT version, created_at FROM main.pm_models WHERE symbol=? AND horizon=? AND is_active=1",
                       (symbol, horizon)).fetchone()
    if cur and (cur[0] == version or cur[1] >= created_at):
        return 0
    conn.execute("UPDATE main.pm_models SET is_active=0 WHERE symbol=? AND horizon=?", (symbol, horizon))
    conn.execute("UPDATE main.pm_models SET is_active=1 WHERE version=? AND symbol=? AND horizon=?", (version, symbol, horizon))
    return 1


def restore(seed_dir: Path | None = None) -> dict:
    """Idempotent. Returns what was done; a missing or unusable bundle is
    reported, never raised."""
    seed_dir = seed_dir or SEED_DIR
    manifest_path = seed_dir / "manifest.json"
    if not manifest_path.is_file():
        return {"status": "no_bundle"}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    bundle = hashlib.sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()[:16]
    done = get_state(STATE_KEY)
    if done and json.loads(done).get("bundle") == bundle:
        return {"status": "already_restored", "bundle": bundle}
    if _sklearn_minor(manifest["sklearn"]) != _sklearn_minor(sklearn.__version__):
        # model files are pickles: only valid for the scikit-learn release that wrote them
        log.error("seed bundle skipped: models need scikit-learn %s, this server has %s", manifest["sklearn"], sklearn.__version__)
        return {"status": "incompatible", "needs": manifest["sklearn"], "has": sklearn.__version__}
    bad = [name for name, digest in manifest["files"].items()
           if not (seed_dir / name).is_file() or _sha256(seed_dir / name) != digest]
    if bad:
        log.error("seed bundle skipped: checksum mismatch or missing file: %s", ", ".join(bad))
        return {"status": "corrupt", "files": bad}

    for name in manifest["files"]:  # model files first, so an active row always has its file
        if not name.endswith(".joblib"):
            continue
        dst = pm.ARTIFACT_DIR / Path(name).relative_to("models")
        if not dst.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            part = dst.with_suffix(".part")
            shutil.copyfile(seed_dir / name, part)
            part.replace(dst)
    report = {"status": "restored", "bundle": bundle, "market": _copy_tables(seed_dir / "market.sqlite.gz", MARKET_TABLES)}
    report["research"] = _copy_tables(seed_dir / "research.sqlite.gz", RESEARCH_TABLES)
    if (seed_dir / "research_live.sqlite.gz").is_file():
        report["research_live"] = _copy_tables(seed_dir / "research_live.sqlite.gz", RESEARCH_LIVE_TABLES)
    set_state(STATE_KEY, json.dumps({"bundle": bundle, "at": utc_now(), "bundle_created_at": manifest["created_at"],
                                     "candles_through": manifest["candles_through"]}))
    log.info("seed bundle restored: %s", report)
    return report
