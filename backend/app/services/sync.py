"""Keeps the local SQLite copy and the permanent PostgreSQL database in step.

Why a copy: pages read megabytes per view, far more than a free PostgreSQL
plan may transfer, and a free host wipes its disk at every restart. So pages
read SQLite, and this module
- restores at start-up: after the seed bundle, only rows the bundle lacks;
- saves after every job: only rows that changed since the last save.

synced_at in PostgreSQL is when this module saved a row after a job. It is
empty for rows that came from a seed bundle (_queue_bundle) and for rows
copied by scripts/migrate_to_postgres.py. An empty synced_at therefore does
not prove that the bundle has the row: at start-up only the keys of such rows
are downloaded, and the full rows only for keys the local copy lacks. No
timestamp is ever written for them.

SQLite triggers note each changed row in _sync_queue, so nothing is compared
or downloaded to find changes. A row leaves the queue only after PostgreSQL
has committed it; a failed save is repeated.

Rules
- Nothing is ever deleted in PostgreSQL from here.
- Saving waits until restoring has worked, so old local data cannot replace
  newer permanent data.
- Accounts are not handled here: they are written to PostgreSQL directly.
- market_prices and the out-of-sample details (pm_oos, backtest_predictions,
  feature_snapshots) are copied once by scripts/migrate_to_postgres.py. Later
  versions stay in the bundle, which Git keeps: every retraining adds about
  55 MB, which would fill a free database within months.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app import pg
from app.db import get_conn, get_state, set_state, utc_now

log = logging.getLogger("cryptosentinel.sync")

TEXT_DAYS = 45            # headlines restored at start-up; older days keep their stored daily sentiment
HISTORY_DAYS = 365        # daily sentiment, forecasts and predictions
SAVE_DELAY = 20           # seconds; jobs that finish together are saved together
RETRY_SECONDS = 300
TEXT_FROM_KEY = "sync_text_from"
STATUS_KEY = "sync_status"
BUNDLE_KEY = "bundle_saved"
STATE_KEYS = ("last_daily_refresh", "last_weekly_train", "last_cron_call")  # the rest of app_state describes one server only


@dataclass(frozen=True)
class Table:
    name: str
    key: tuple[str, ...]
    update: tuple[str, ...] = ()      # columns a later save may change; () = a saved row never changes
    only_if: str = "TRUE"             # extra condition for that change (t = stored row)
    restore: str | None = None        # which saved rows a start-up needs; None = the bundle has them
    local_wins: bool = False          # restore only what is missing locally
    save_if: str = "1"                # local rows worth keeping (SQLite, t = local row)
    window: str | None = None         # the same rows whatever their synced_at; None = restore

    @property
    def days(self) -> str:
        return self.window or self.restore


CANDLE = ("pair", "quote_currency", "open", "high", "low", "close", "base_volume", "quote_volume", "trade_count", "taker_buy_quote_volume",
          "fetched_at")
DAILY = ("n_records", "n_news", "n_social", "sent_mean", "sent_std", "pos_prop", "neu_prop", "neg_prop", "sent_news", "sent_social", "computed_at")
TICKER = ("pair", "quote_currency", "fetched_at", "window_close_at", "last_price", "change_24h", "change_pct_24h", "high_24h", "low_24h",
          "base_volume_24h", "quote_volume_24h", "trade_count_24h")
PROVIDER = ("last_attempt_at", "last_success_at", "last_error_at", "last_error", "consecutive_failures", "last_latency_ms",
            "last_probe_at", "last_probe_ok", "last_probe_ms", "last_probe_error")
TEXT_DATES = '{r}.published_date COLLATE "C" >= %(text)s'
TEXT_WINDOW = "{r}.synced_at IS NOT NULL AND " + TEXT_DATES

# Parents before children.
TABLES: tuple[Table, ...] = (
    Table("ohlcv_daily", ("symbol", "date", "provider"), CANDLE, restore='t.date COLLATE "C" >= %(text)s'),
    Table("market_snapshots", ("symbol", "provider", "fetched_at"),
          restore="t.fetched_at = (SELECT MAX(m.fetched_at) FROM market_snapshots m WHERE m.symbol = t.symbol)",
          # taken every few minutes: only the newest one at each save is kept for good
          save_if="t.fetched_at = (SELECT MAX(m.fetched_at) FROM market_snapshots m WHERE m.symbol = t.symbol)"),
    Table("exchange_tickers", ("symbol", "provider"), TICKER, restore="TRUE", local_wins=True),
    Table("provider_status", ("provider",), PROVIDER, restore="TRUE", local_wins=True),
    Table("job_runs", ("job", "trigger", "started_at"), ("finished_at", "status", "n_inserted", "n_updated", "details_json", "error"),
          restore='t.started_at COLLATE "C" >= %(jobs)s', local_wins=True,
          save_if="t.status <> 'running' AND NOT (t.job IN ('quotes', 'snapshots') AND t.status = 'ok')"),
    Table("ingestion_log", ("kind", "source", "started_at"), ("finished_at", "status", "n_fetched", "n_inserted", "message"),
          restore='t.started_at COLLATE "C" >= %(jobs)s', local_wins=True, save_if="t.status <> 'running'"),
    Table("app_state", ("key",), ("value",), restore="t.key = ANY(%(state)s)", local_wins=True,
          save_if=f"t.key IN {STATE_KEYS}"),
    Table("text_records", ("content_hash",), ("excluded_reason",), restore=TEXT_WINDOW.format(r="t"), window=TEXT_DATES.format(r="t")),
    Table("text_assets", ("content_hash", "symbol"), restore=TEXT_WINDOW.format(r="r"), window=TEXT_DATES.format(r="r")),
    Table("sentiment_scores", ("content_hash", "engine"), restore=TEXT_WINDOW.format(r="r"), window=TEXT_DATES.format(r="r")),
    Table("text_coverage", ("date", "source"), ("n_fetched", "collected_at"), restore='t.date COLLATE "C" >= %(history)s'),
    Table("daily_sentiment", ("symbol", "date", "engine"), DAILY, restore='t.date COLLATE "C" >= %(history)s'),
    Table("model_runs", ("run_id",), ("status", "summary_json", "message")),
    Table("model_evaluations", ("run_id", "symbol", "horizon")),
    Table("sentiment_engine_evaluations", ("engine", "segment"), ("evaluated_at", "n", "metrics_json")),
    Table("forecasts", ("run_id", "symbol", "horizon", "model_name", "feature_date"), ("realized_return", "realized_at"),
          only_if="t.realized_return IS NULL",
          restore='t.feature_date COLLATE "C" >= %(text)s OR (t.is_primary = 1 AND t.feature_date COLLATE "C" >= %(history)s)'),
    Table("pm_models", ("version", "symbol", "horizon"), ("is_active",)),
    Table("pm_predictions", ("version", "symbol", "horizon", "feature_date"), ("realized_return", "realized_at"),
          only_if="t.realized_return IS NULL", restore='t.feature_date COLLATE "C" >= %(history)s'),
)
BY_NAME = {t.name: t for t in TABLES}
CHILDREN = ("text_assets", "sentiment_scores")  # linked to their text by its content, because ids are local to one database
TIMES = {"computed_at", "fetched_at", "collected_at", "evaluated_at"}  # a new time alone is not a change

# Bundle rows PostgreSQL may lack after a new bundle was deployed. Existing rows win.
BUNDLE_ROWS = {
    "ohlcv_daily": "date >= date('now', '-60 day')", "text_records": "source <> 'cryptopanic_sample'",
    "text_assets": "text_id IN (SELECT id FROM text_records WHERE source <> 'cryptopanic_sample')",
    "sentiment_scores": "text_id IN (SELECT id FROM text_records WHERE source <> 'cryptopanic_sample')",
    "text_coverage": "1", "daily_sentiment": "1", "model_runs": "1", "model_evaluations": "1", "sentiment_engine_evaluations": "1",
    "forecasts": "1", "pm_models": "1", "pm_predictions": "1"}

_save_lock = threading.Lock()
_timer_lock = threading.Lock()
_timer: threading.Timer | None = None
_active = False      # start() has run in this process
_restored = False


def enabled() -> bool:
    return pg.enabled()


# ── Local change log ───────────────────────────────────────────────────────

def install_triggers() -> None:
    with get_conn() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS _sync_queue (seq INTEGER PRIMARY KEY AUTOINCREMENT, tbl TEXT NOT NULL,
                        rid INTEGER NOT NULL, keep INTEGER NOT NULL DEFAULT 0, UNIQUE (tbl, rid))""")
        conn.execute("CREATE TABLE IF NOT EXISTS _sync_meta (paused INTEGER NOT NULL)")
        if conn.execute("SELECT COUNT(*) AS n FROM _sync_meta").fetchone()["n"] == 0:
            conn.execute("INSERT INTO _sync_meta(paused) VALUES (0)")
        for t in TABLES:
            only = f" AND NEW.key IN {STATE_KEYS}" if t.name == "app_state" else ""  # not this module's own notes
            for event in ("INSERT", "UPDATE"):
                # Not INSERT OR REPLACE: inside a trigger SQLite uses the outer statement's
                # conflict rule, and an upsert would then fail on a row that is already queued.
                conn.execute(f"""CREATE TRIGGER IF NOT EXISTS _sync_{t.name}_{event.lower()} AFTER {event} ON {t.name}
                                 WHEN (SELECT paused FROM _sync_meta) = 0{only}
                                 BEGIN
                                   DELETE FROM _sync_queue WHERE tbl='{t.name}' AND rid=NEW.rowid;
                                   INSERT INTO _sync_queue(tbl, rid) VALUES ('{t.name}', NEW.rowid);
                                 END""")


def local_columns(conn, table: str) -> list[str]:
    """Columns that mean the same in every database (no local ids)."""
    cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]
    return [c for c in cols if c != "id" and not (table in CHILDREN and c == "text_id")]


def transfer_columns(conn, table: str) -> list[str]:
    return (["content_hash"] if table in CHILDREN else []) + local_columns(conn, table)


def select_local(conn, table: str, where: str = "1", params=(), extra: str = "") -> str:
    """SELECT of the transferable columns; t is the row, r its text."""
    cols = (["r.content_hash"] if table in CHILDREN else []) + [f"t.{c}" for c in local_columns(conn, table)]
    join = " JOIN text_records r ON r.id = t.text_id" if table in CHILDREN else ""
    return f"SELECT {extra}{', '.join(cols)} FROM {table} t{join} WHERE {where}"


# ── Writing to PostgreSQL ──────────────────────────────────────────────────

def _clean(row) -> tuple:
    return tuple(v.replace("\x00", "") if isinstance(v, str) else v for v in row)  # PostgreSQL text cannot hold NUL


def load(cur, table: str, cols: list[str], rows) -> str:
    """Streams rows into a temporary table that lives until the transaction ends."""
    tmp = f"_in_{table}"
    cur.execute(f"DROP TABLE IF EXISTS pg_temp.{tmp}")
    if table in CHILDREN:
        source = ", ".join("r.content_hash" if c == "content_hash" else f"t.{c}" for c in cols) + f" FROM {table} t JOIN text_records r ON r.id = t.text_id"
    else:
        source = ", ".join(cols) + f" FROM {table}"
    cur.execute(f"CREATE TEMP TABLE {tmp} ON COMMIT DROP AS SELECT {source} WITH NO DATA")
    with cur.copy(f"COPY {tmp} ({', '.join(cols)}) FROM STDIN") as copy:
        for row in rows:
            copy.write_row(_clean(row))
    return tmp


def one_per_key(rows: list[tuple], cols: list[str], key: tuple[str, ...]) -> list[tuple]:
    """Two runs of a job can start in the same second. PostgreSQL rejects a
    whole statement that writes one key twice, so the later row is sent."""
    at = [cols.index(k) for k in key]
    return list({tuple(r[i] for i in at): r for r in rows}.values())


def merge(cur, table: str, cols: list[str], key: tuple[str, ...], *, update: tuple[str, ...] = (), only_if: str = "TRUE",
          synced_at: str | None = None, has_synced: bool = True) -> int:
    """Adds the loaded rows. Existing rows are left alone except for the
    `update` columns, and those only when a value really differs."""
    tmp = f"_in_{table}"
    stamp_col, stamp = (", synced_at", ", %(now)s::text") if has_synced else ("", "")
    args = {"now": synced_at}
    if table in CHILDREN:
        own = [c for c in cols if c != "content_hash"]
        cur.execute(f"""INSERT INTO {table}(text_id, {', '.join(own)}{stamp_col})
                        SELECT r.id, {', '.join('i.' + c for c in own)}{stamp} FROM {tmp} i JOIN text_records r ON r.content_hash = i.content_hash
                        ON CONFLICT DO NOTHING""", args)
        return cur.rowcount
    insert = f"INSERT INTO {table} AS t ({', '.join(cols)}{stamp_col}) SELECT {', '.join(cols)}{stamp} FROM {tmp}"
    if table == "text_records":  # two unique rules (content, and source + external id): any clash means "already stored"
        cur.execute(insert + " ON CONFLICT DO NOTHING", args)
        n = cur.rowcount
        if update:
            cur.execute(f"""UPDATE text_records t SET excluded_reason = i.excluded_reason, synced_at = %(now)s::text FROM {tmp} i
                            WHERE t.content_hash = i.content_hash AND t.excluded_reason IS DISTINCT FROM i.excluded_reason""", args)
            n += cur.rowcount
        return n
    if not update:
        cur.execute(insert + " ON CONFLICT DO NOTHING", args)
        return cur.rowcount
    compare = [c for c in update if c not in TIMES] or list(update)
    sets = ", ".join(f"{c} = excluded.{c}" for c in update) + (", synced_at = excluded.synced_at" if has_synced else "")
    cur.execute(f"""{insert} ON CONFLICT ({', '.join(key)}) DO UPDATE SET {sets}
                    WHERE ({only_if}) AND ({' OR '.join(f't.{c} IS DISTINCT FROM excluded.{c}' for c in compare)})""", args)
    return cur.rowcount


# ── Save ───────────────────────────────────────────────────────────────────

def save() -> dict:
    """Writes all queued rows in one transaction. Safe to repeat."""
    if not enabled():
        return {"status": "disabled"}
    with _save_lock:
        try:
            if not _restored:
                restore()
            report = _save_queue()
            _report(ok=True, **report)
            return {"status": "ok", **report}
        except Exception as exc:  # noqa: BLE001 — the queue keeps the rows; the type never contains the address
            log.error("saving to the permanent database failed (%s); it will be repeated", type(exc).__name__)
            _report(ok=False, error=type(exc).__name__)
            return {"status": "error", "error": type(exc).__name__}


def _save_queue() -> dict:
    written, sent = {}, 0
    with get_conn() as local:
        local.execute("BEGIN")  # one consistent view of the queue and the rows
        last = local.execute("SELECT COALESCE(MAX(seq), 0) AS s FROM _sync_queue").fetchone()["s"]
        batches = []
        for t in TABLES:
            for keep in (1, 0):  # bundle rows only fill gaps; changed rows may update
                if not local.execute("SELECT 1 FROM _sync_queue WHERE tbl=? AND keep=? AND seq<=? LIMIT 1", (t.name, keep, last)).fetchone():
                    continue
                q = select_local(local, t.name, f"({t.save_if}) AND t.rowid IN (SELECT rid FROM _sync_queue WHERE tbl=? AND keep=? AND seq<=?)") + " ORDER BY t.rowid"
                rows = [tuple(r) for r in local.execute(q, (t.name, keep, last))]
                if rows:
                    cols = transfer_columns(local, t.name)
                    batches.append((t, keep, cols, one_per_key(rows, cols, t.key)))
    if batches:
        now = utc_now()
        with pg.connection() as remote, remote.raw.cursor() as cur:
            for t, keep, cols, rows in batches:
                load(cur, t.name, cols, rows)
                n = merge(cur, t.name, cols, t.key, update=() if keep else t.update, only_if=t.only_if, synced_at=None if keep else now)
                written[t.name] = written.get(t.name, 0) + n
                sent += len(rows)
    with get_conn() as local:  # a row changed again meanwhile has a higher seq and stays
        local.execute("DELETE FROM _sync_queue WHERE seq <= ?", (last,))
    return {"rows_sent": sent, "rows_written": {k: v for k, v in written.items() if v}}


def save_soon(delay: float = SAVE_DELAY) -> None:
    """Called when a job ends. Several jobs in a row share one save."""
    global _timer
    if not enabled() or not _active:
        return
    with _timer_lock:
        if _timer is not None and _timer.is_alive():
            return
        _timer = threading.Timer(delay, _timed_save)
        _timer.daemon = True
        _timer.start()


def _timed_save() -> None:
    global _timer
    with _timer_lock:
        _timer = None
    if save()["status"] == "error":
        save_soon(RETRY_SECONDS)


# ── Restore ────────────────────────────────────────────────────────────────

def _windows(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    def day(n):
        return (now - timedelta(days=n)).strftime("%Y-%m-%d")
    raw = get_state("seed_restored")
    bundle_day = json.loads(raw)["candles_through"] if raw else day(0)
    return {"text": min(day(TEXT_DAYS), bundle_day), "history": day(HISTORY_DAYS), "jobs": day(14), "state": list(STATE_KEYS)}


def restore() -> dict:
    """Downloads the saved rows the bundle lacks and puts them in the local copy.
    Nothing is written locally until every download has worked."""
    global _restored
    windows, got, size, unsynced = _windows(), {}, 0, {}
    with get_conn() as local:
        columns = {t.name: transfer_columns(local, t.name) for t in TABLES}
        assets = [tuple(r) for r in local.execute("SELECT symbol, name, coingecko_id, binance_symbol, active FROM assets")]
    with pg.connection() as remote, remote.raw.cursor() as cur:
        # news links refer to these rows; a new database does not have them yet
        cur.executemany("INSERT INTO assets(symbol, name, coingecko_id, binance_symbol, active) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", assets)
        for t in TABLES:
            if t.restore is None:
                continue
            child = t.name in CHILDREN
            cols = ", ".join("r.content_hash" if c == "content_hash" and child else f"t.{c}" for c in columns[t.name])
            join = " JOIN text_records r ON r.id = t.text_id" if child else ""
            cur.execute(f"SELECT {cols} FROM {t.name} t{join} WHERE t.synced_at IS NOT NULL AND ({t.restore})", windows)
            got[t.name] = [tuple(r.values()) for r in cur.fetchall()]
            extra, key_bytes = _unsynced_rows(cur, t, cols, join, windows)
            if extra:
                got[t.name] += extra
                unsynced[t.name] = len(extra)
            size += _size(got[t.name]) + key_bytes
        cur.execute("""INSERT INTO sync_transfer AS s (month, restores, bytes_read) VALUES (%s, 1, %s)
                       ON CONFLICT (month) DO UPDATE SET restores = s.restores + 1, bytes_read = s.bytes_read + excluded.bytes_read
                       RETURNING restores, bytes_read""", (utc_now()[:7], size))
        month = cur.fetchone()
        saved = cur.execute("SELECT value FROM app_state WHERE key=%s", (BUNDLE_KEY,)).fetchone()
    with get_conn() as local:
        local.execute("BEGIN IMMEDIATE")  # the pause is never visible to other writers
        local.execute("UPDATE _sync_meta SET paused=1")
        for t in TABLES:
            if got.get(t.name):
                _write_local(local, t, columns[t.name], got[t.name])
        local.execute("UPDATE _sync_meta SET paused=0")
    set_state(TEXT_FROM_KEY, windows["text"])
    _restored = True
    _queue_bundle(saved["value"] if saved else None)
    report = {"rows": {k: len(v) for k, v in got.items() if v}, "not_synced": unsynced, "bytes": size,
              "month_restores": month["restores"], "month_bytes": month["bytes_read"]}
    set_state("sync_restored", json.dumps({"at": utc_now(), **report}))
    log.info("restored from the permanent database: %s", report)
    return report


def _size(rows) -> int:
    """Roughly what the rows cost to download."""
    return sum(7 + sum(4 + len(str(v).encode()) for v in r if v is not None) for r in rows)


def _unsynced_rows(cur, t: Table, cols: str, join: str, windows: dict) -> tuple[list[tuple], int]:
    """Rows a start-up needs that the synced_at query above does not return:
    from a bundle or from the one-time copy (empty synced_at), or, for news
    links and scores, rows whose headline has none. The bundle has most of
    them, so only their keys are downloaded; full rows only for keys the local
    copy lacks. Returns the rows and the bytes the keys cost."""
    child = t.name in CHILDREN
    keys = ", ".join("r.content_hash" if k == "content_hash" and child else f"t.{k}" for k in t.key)
    where = f"({t.days}) AND (t.synced_at IS NOT NULL AND ({t.restore})) IS NOT TRUE"
    cur.execute(f"SELECT {keys} FROM {t.name} t{join} WHERE {where}", windows)
    remote = [tuple(r.values()) for r in cur.fetchall()]
    if not remote:
        return [], 0
    with get_conn() as local:
        have = {tuple(r) for r in local.execute(f"SELECT {keys} FROM {t.name} t{join}")}
    want = [k for k in remote if k not in have]
    if not want:
        return [], _size(remote)
    tmp = f"_want_{t.name}"
    cur.execute(f"DROP TABLE IF EXISTS pg_temp.{tmp}")
    cur.execute(f"CREATE TEMP TABLE {tmp} ON COMMIT DROP AS SELECT {keys} FROM {t.name} t{join} WITH NO DATA")
    with cur.copy(f"COPY {tmp} ({', '.join(t.key)}) FROM STDIN") as copy:
        for k in want:
            copy.write_row(k)
    match = " AND ".join(f"{'r.content_hash' if k == 'content_hash' and child else 't.' + k} = w.{k}" for k in t.key)  # key columns are NOT NULL
    cur.execute(f"SELECT {cols} FROM {t.name} t{join} JOIN {tmp} w ON {match} WHERE {where}", windows)
    return [tuple(r.values()) for r in cur.fetchall()], _size(remote)


def _write_local(conn, t: Table, cols: list[str], rows: list[tuple]) -> None:
    marks = ", ".join("?" * len(cols))
    if t.name in CHILDREN:
        own = cols[1:]
        conn.executemany(f"INSERT OR IGNORE INTO {t.name}(text_id, {', '.join(own)}) SELECT id, {', '.join('?' * len(own))} FROM text_records WHERE content_hash=?",
                         [(*r[1:], r[0]) for r in rows])
        return
    if t.name in {"job_runs", "ingestion_log", "market_snapshots"}:  # no unique rule in SQLite
        key = [cols.index(k) for k in t.key]
        order = cols.index(t.key[-1])
        conn.executemany(f"INSERT INTO {t.name}({', '.join(cols)}) SELECT {marks} WHERE NOT EXISTS (SELECT 1 FROM {t.name} WHERE "
                         + " AND ".join(f"{k}=?" for k in t.key) + ")",
                         [(*r, *(r[i] for i in key)) for r in sorted(rows, key=lambda r: r[order])])
        return
    conn.executemany(f"INSERT OR IGNORE INTO {t.name}({', '.join(cols)}) VALUES ({marks})", rows)
    if t.update and not t.local_wins:
        conn.executemany(f"UPDATE {t.name} SET {', '.join(c + '=?' for c in t.update)} WHERE {' AND '.join(k + '=?' for k in t.key)}",
                         [tuple(r[cols.index(c)] for c in (*t.update, *t.key)) for r in rows])


def _queue_bundle(saved: str | None) -> None:
    """After a new bundle was deployed, its new rows are saved once."""
    raw = get_state("seed_restored")
    bundle = json.loads(raw)["bundle"] if raw else None
    if not bundle or saved == bundle:
        return
    with get_conn() as conn:
        for name, where in BUNDLE_ROWS.items():
            keep = 0 if name == "pm_models" else 1  # which model is active does change with a new bundle
            conn.execute(f"INSERT OR IGNORE INTO _sync_queue(tbl, rid, keep) SELECT '{name}', rowid, {keep} FROM {name} WHERE {where}")
    _save_queue()
    with pg.connection() as remote:
        remote.execute("INSERT INTO app_state(key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value=excluded.value", (BUNDLE_KEY, bundle))


# ── Life cycle ─────────────────────────────────────────────────────────────

def start() -> None:
    """Runs after the seed bundle is in place and before pages are served. If
    the database cannot be reached, the site starts with the bundle and the
    next save restores first."""
    global _active, _restored
    if not enabled():
        return
    _restored = False
    install_triggers()
    _active = True
    for attempt in (1, 2):
        try:
            report = restore()
            _report(ok=True, rows_sent=0, rows_written={})
            log.info("start-up download: %.2f MB (this month %.0f MB)", report["bytes"] / 1e6, report["month_bytes"] / 1e6)
            return
        except Exception as exc:  # noqa: BLE001
            log.error("restoring from the permanent database failed (%s), attempt %d", type(exc).__name__, attempt)
            _report(ok=False, error=type(exc).__name__)
            time.sleep(2 if attempt == 1 else 0)
    save_soon(RETRY_SECONDS)


def stop() -> None:
    """Last save before the host stops the process."""
    global _active, _timer
    if not _active:
        return
    _active = False
    with _timer_lock:
        if _timer is not None:
            _timer.cancel()
            _timer = None
    if _restored:
        save()
    pg.close()


def text_from() -> str | None:
    """Earlier days may lack headlines in the local copy, so their stored
    daily sentiment must not be recomputed."""
    return get_state(TEXT_FROM_KEY) if enabled() else None


def _report(ok: bool, **info) -> None:
    raw = get_state(STATUS_KEY)
    last = json.loads(raw) if raw else {}
    now = utc_now()
    set_state(STATUS_KEY, json.dumps({"last_success_at": now if ok else last.get("last_success_at"),
                                      "last_error_at": last.get("last_error_at") if ok else now,
                                      "error": None if ok else info.get("error"), "ok": ok}))


def status() -> dict:
    """For the status page. Never contains the address of the database."""
    if not enabled():
        return {"configured": False}
    raw, restored = get_state(STATUS_KEY), get_state("sync_restored")
    with get_conn() as conn:
        exists = conn.execute("SELECT 1 FROM sqlite_master WHERE name='_sync_queue'").fetchone()
        waiting = conn.execute("SELECT COUNT(*) AS n FROM _sync_queue").fetchone()["n"] if exists else 0
    return {"configured": True, **(json.loads(raw) if raw else {}), "restored": json.loads(restored) if restored else None, "rows_waiting": waiting}
