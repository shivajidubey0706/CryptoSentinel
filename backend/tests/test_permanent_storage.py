"""Permanent storage: schema, saving, restoring after a wiped disk, accounts,
the copy script and failures. Tests with the `postgres` fixture need a real
server (TEST_DATABASE_URL); the others always run."""

import json
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import pg
from app.db import get_conn, get_state, init_db, set_database_path, set_state, utc_now
from app.services import aggregation, sync
from tests.conftest import patch_settings

H = {"X-Requested-With": "CryptoSentinel"}
PW = "correct horse battery"
TODAY = datetime.now(timezone.utc).date()


def day(n: int) -> str:
    return (TODAY - timedelta(days=n)).isoformat()


# ── Without a server ───────────────────────────────────────────────────────

def test_both_schemas_have_the_same_tables_and_columns(temp_db):
    kinds = {"TEXT": "TEXT", "INTEGER": "BIGINT", "REAL": "DOUBLE"}
    sql = re.sub(r"--[^\n]*", "", (pg.MIGRATIONS_DIR / "0001_initial.sql").read_text(encoding="utf-8"))
    remote = {}
    for name, body in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);", sql, re.S):
        parts = [p.strip() for p in re.split(r",(?![^(]*\))", body)]
        remote[name] = {p.split()[0]: p.split()[1] for p in parts if p.split()[0] not in {"UNIQUE", "PRIMARY"}}
    with get_conn() as conn:
        tables = [r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite%' AND name <> 'schema_version'")]
        local = {t: {r["name"]: kinds[r["type"]] for r in conn.execute(f"PRAGMA table_info({t})")} for t in tables}
    assert remote == local and len(local) == 28


def test_every_table_is_accounted_for(temp_db):
    from scripts import migrate_to_postgres as m
    with get_conn() as conn:
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite%'")}
    assert tables == set(m.ORDER) | set(m.ACCOUNT_TABLES) | set(m.NOT_COPIED)


def test_migration_files_never_destroy_data():
    for _, path in pg.migration_files():
        assert not re.search(r"\b(DROP|TRUNCATE|DELETE\s+FROM)\b", re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8")), re.I), path.name


def test_connection_string_is_not_shown(monkeypatch, temp_db):
    secret = "postgresql://someone:topsecret@db.example.com/x"
    new = patch_settings(monkeypatch, database_url=secret)
    assert "topsecret" not in repr(new)
    assert "topsecret" not in json.dumps(sync.status()) and "example.com" not in json.dumps(sync.status())


def test_unavailable_database_gives_503_and_never_a_local_account(monkeypatch, temp_db, no_rate_limit):
    import main
    from contextlib import contextmanager

    @contextmanager
    def down():
        raise pg.Unavailable("OperationalError")
        yield
    patch_settings(monkeypatch, database_url="postgresql://db.example.com/x", scrypt_n=2**12)
    monkeypatch.setattr(pg, "connection", down)
    monkeypatch.setattr(sync, "start", lambda: None)
    with TestClient(main.app) as c:
        r = c.post("/api/v1/auth/register", json={"email": "a@example.com", "password": PW}, headers=H)
        assert r.status_code == 503 and "Accounts are temporarily unavailable" in r.json()["detail"]
        assert c.post("/api/v1/auth/login", json={"email": "a@example.com", "password": PW}, headers=H).status_code == 503
        assert c.get("/api/v1/assets").status_code == 200 and c.get("/health").status_code == 200
    with get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"] == 0


def _queue() -> set:
    with get_conn() as conn:
        return {(r["tbl"], r["keep"]) for r in conn.execute("SELECT tbl, keep FROM _sync_queue")}


def test_changes_are_noted_and_failed_saves_keep_them(monkeypatch, temp_db):
    sync.install_triggers()
    sync.install_triggers()  # repeatable
    _candle("BTC", day(1), 100.0)
    assert _queue() == {("ohlcv_daily", 0)}
    patch_settings(monkeypatch, database_url="postgresql://db.example.com/x")

    def broken():
        raise pg.Unavailable("OperationalError")
    monkeypatch.setattr(pg, "connection", broken)
    assert sync.save() == {"status": "error", "error": "Unavailable"}
    assert _queue() == {("ohlcv_daily", 0)} and sync.status()["ok"] is False and sync.status()["rows_waiting"] == 1


@pytest.mark.parametrize("statement", [
    "INSERT INTO ohlcv_daily{c} VALUES {v} ON CONFLICT(symbol,date,provider) DO UPDATE SET close=excluded.close",
    "INSERT OR REPLACE INTO ohlcv_daily{c} VALUES {v}",
    "INSERT OR IGNORE INTO ohlcv_daily{c} VALUES {v}",
    "UPDATE ohlcv_daily SET close=2"])
def test_a_row_that_is_already_waiting_can_change_again(temp_db, statement):
    """SQLite applies the outer statement's conflict rule inside a trigger, so
    the trigger must not depend on its own."""
    sync.install_triggers()
    sql = statement.format(c="(symbol,date,provider,pair,quote_currency,open,high,low,close,fetched_at)", v="('BTC','2026-01-01','binance','X','USDT',1,1,1,2,'x')")
    _candle("BTC", "2026-01-01", 1.0)
    for _ in range(3):
        with get_conn() as conn:
            conn.execute(sql)
    with get_conn() as conn:
        rid = conn.execute("SELECT rowid AS r FROM ohlcv_daily").fetchone()["r"]
        assert rid in [r["rid"] for r in conn.execute("SELECT rid FROM _sync_queue WHERE tbl='ohlcv_daily'")]


def test_old_daily_sentiment_is_kept_when_headlines_are_not_local(monkeypatch, temp_db):
    patch_settings(monkeypatch, database_url="postgresql://db.example.com/x")
    set_state(sync.TEXT_FROM_KEY, day(45))
    with get_conn() as conn:
        conn.execute("INSERT INTO daily_sentiment(symbol,date,engine,n_records,n_news,n_social,sent_mean,computed_at) VALUES ('BTC',?,'vader',9,9,0,0.5,'x')", (day(90),))
        conn.execute("INSERT INTO daily_sentiment(symbol,date,engine,n_records,n_news,n_social,sent_mean,computed_at) VALUES ('BTC',?,'vader',9,9,0,0.5,'x')", (day(2),))
    _text("Bitcoin rises", day(2), score=0.1)
    aggregation.aggregate("vader")
    with get_conn() as conn:
        rows = {r["date"]: r["n_records"] for r in conn.execute("SELECT date, n_records FROM daily_sentiment")}
    assert rows[day(90)] == 9 and rows[day(2)] == 1


def test_rows_with_the_same_key_are_sent_once():
    rows = [("predict", "api", "t1", "error"), ("predict", "api", "t1", "ok"), ("predict", "api", "t2", "ok")]
    assert sync.one_per_key(rows, ["job", "trigger", "started_at", "status"], sync.BY_NAME["job_runs"].key) == rows[1:]


# ── Helpers ────────────────────────────────────────────────────────────────

def _candle(symbol, d, close):
    with get_conn() as conn:
        conn.execute("""INSERT INTO ohlcv_daily(symbol,date,provider,pair,quote_currency,open,high,low,close,fetched_at)
                        VALUES (?,?,'binance','X','USDT',?,?,?,?,?) ON CONFLICT(symbol,date,provider) DO UPDATE SET close=excluded.close, high=excluded.high""",
                     (symbol, d, close, close, close, close, utc_now()))


def _text(title, d, score=0.5, source="rss:x.com"):
    with get_conn() as conn:
        tid = conn.execute("""INSERT INTO text_records(source,source_type,published_at,published_date,title,clean_text,content_hash,template_hash,collected_at)
                              VALUES (?,'news',?,?,?,?,?,?,?)""", (source, d + "T10:00:00Z", d, title, title, "h" + title, "t" + title, utc_now())).lastrowid
        conn.execute("INSERT INTO text_assets(text_id,symbol,method) VALUES (?,'BTC','keyword')", (tid,))
        conn.execute("INSERT INTO sentiment_scores(text_id,engine,score,label,scored_at) VALUES (?,'vader',?,'positive',?)", (tid, score, utc_now()))


def _prediction(d, realized=None):
    with get_conn() as conn:
        conn.execute("""INSERT INTO pm_predictions(version,symbol,horizon,created_at,feature_date,target_date,reference_price,predicted_return,regressor,realized_return)
                        VALUES ('v1','BTC',1,?,?,?,100,0.0,'zero',?)""", (utc_now(), d, d, realized))


def _wipe_disk(tmp_path, name):
    """What a restart on a free host does: new empty file, new process state."""
    pg.close()
    sync._restored = sync._active = False
    set_database_path(tmp_path / name / "app.db")
    init_db()


def _remote(sql, params=()):
    with pg.connection() as c:
        return c.execute(sql, params).fetchall()


def _local(sql):
    with get_conn() as conn:
        return [tuple(r) for r in conn.execute(sql).fetchall()]


@pytest.fixture(autouse=True)
def _fresh_state():
    yield
    if sync._timer is not None:
        sync._timer.cancel()
    sync._timer, sync._restored, sync._active = None, False, False


# ── With a real server ─────────────────────────────────────────────────────

def test_migrations_run_once_even_in_parallel(postgres):
    import psycopg
    errors = []

    def run():
        try:
            with psycopg.connect(postgres) as raw:
                pg.migrate(raw)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
    threads = [threading.Thread(target=run) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    assert [r["version"] for r in _remote("SELECT version FROM schema_version ORDER BY version")] == [1, 2]
    with psycopg.connect(postgres) as raw:
        assert pg.migrate(raw) == []


def test_failed_migration_leaves_nothing_behind(postgres, monkeypatch, tmp_path):
    import psycopg
    for n, p in pg.migration_files():
        (tmp_path / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "0003_broken.sql").write_text("CREATE TABLE half_done (x TEXT); SELECT no_such_function();", encoding="utf-8")
    monkeypatch.setattr(pg, "MIGRATIONS_DIR", tmp_path)
    with psycopg.connect(postgres) as raw, pytest.raises(psycopg.Error):
        pg.migrate(raw)
    with psycopg.connect(postgres) as raw:
        assert raw.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 2
        assert raw.execute("SELECT to_regclass('half_done')").fetchone()[0] is None


def test_accounts_survive_a_restart_with_an_empty_disk(postgres, temp_db, tmp_path, monkeypatch, no_rate_limit):
    import main
    patch_settings(monkeypatch, scrypt_n=2**12)
    with TestClient(main.app) as c:
        csrf = c.post("/api/v1/auth/register", json={"email": "keep@example.com", "password": PW}, headers=H).json()["csrf_token"]
        assert c.put("/api/v1/me/watchlist/ETH", headers={"X-CSRF-Token": csrf}).status_code == 200
        assert c.put("/api/v1/me/preferences", json={"default_coin": "SOL", "theme": "dark"}, headers={"X-CSRF-Token": csrf}).status_code == 200
        cookie = c.cookies["cs_session"]
    assert _local("SELECT COUNT(*) FROM users") == [(0,)]  # nothing of it on the temporary disk
    _wipe_disk(tmp_path, "second")
    with TestClient(main.app, cookies={"cs_session": cookie}) as c:
        assert c.get("/api/v1/auth/me").json()["user"]["email"] == "keep@example.com"  # still signed in
    with TestClient(main.app) as c:
        assert c.post("/api/v1/auth/login", json={"email": "keep@example.com", "password": "wrong password!"}, headers=H).status_code == 401
        assert c.post("/api/v1/auth/login", json={"email": "keep@example.com", "password": PW}, headers=H).status_code == 200
        assert [i["symbol"] for i in c.get("/api/v1/me/watchlist").json()["items"]] == ["ETH"]
        p = c.get("/api/v1/me/preferences").json()["preferences"]
        assert p["default_coin"] == "SOL" and p["theme"] == "dark"
    stored = _remote("SELECT password_hash FROM users")[0]["password_hash"]
    assert stored.startswith("scrypt$") and PW not in stored


def test_simultaneous_registrations_create_one_account(postgres, monkeypatch):
    from app.services import auth
    patch_settings(monkeypatch, scrypt_n=2**12)
    results = []

    def run():
        try:
            results.append(auth.register("same@example.com", PW, None)["email"])
        except auth.AuthError as exc:
            results.append(exc.status)
    threads = [threading.Thread(target=run) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(map(str, results)) == ["409"] * 4 + ["same@example.com"]


def test_a_closed_connection_is_replaced(postgres):
    import psycopg
    assert _remote("SELECT 1 AS x")[0]["x"] == 1
    with psycopg.connect(postgres, autocommit=True) as admin:  # what Neon does when it goes to sleep
        admin.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid()")
    assert _remote("SELECT 1 AS x")[0]["x"] == 1


def test_saved_data_returns_after_a_restart(postgres, temp_db, tmp_path):
    sync.start()
    _candle("BTC", day(1), 100.0)
    _text("Bitcoin rises", day(1), 0.7)
    _text("Old story", day(200), 0.2)
    _prediction(day(1))
    set_state("last_daily_refresh", '{"day": "x"}')
    set_state("scheduler_lease", "only for this server")
    with get_conn() as conn:
        conn.execute("INSERT INTO job_runs(job,trigger,started_at,status) VALUES ('predict','api',?,'ok')", (day(0) + "T01:00:00Z",))
        conn.execute("INSERT INTO job_runs(job,trigger,started_at,status) VALUES ('quotes','api',?,'ok')", (day(0) + "T01:00:00Z",))
    assert sync.save()["status"] == "ok" and _queue() == set()
    assert sync.save()["rows_sent"] == 0
    _wipe_disk(tmp_path, "second")
    _text("Takes the first id here", day(3))  # so local ids differ from before
    sync.start()
    assert _local("SELECT symbol, close FROM ohlcv_daily") == [("BTC", 100.0)]
    assert _local("""SELECT t.title, a.symbol, s.score FROM text_records t JOIN text_assets a ON a.text_id=t.id
                     JOIN sentiment_scores s ON s.text_id=t.id WHERE t.title='Bitcoin rises'""") == [("Bitcoin rises", "BTC", 0.7)]
    assert _local("SELECT COUNT(*) FROM text_records WHERE title='Old story'") == [(0,)]  # outside the window, but kept for good:
    assert _remote("SELECT COUNT(*) AS n FROM text_records WHERE title='Old story'")[0]["n"] == 1
    assert _local("SELECT COUNT(*) FROM pm_predictions") == [(1,)] and _local("SELECT job FROM job_runs") == [("predict",)]
    assert get_state("last_daily_refresh") == '{"day": "x"}' and get_state("scheduler_lease") is None
    assert ("ohlcv_daily", 0) not in _queue()  # restoring is not a change
    st = sync.status()
    assert st["configured"] and st["ok"] and st["restored"]["bytes"] > 0 and st["restored"]["month_restores"] == 2


def test_saving_updates_only_real_changes_and_never_deletes(postgres, temp_db):
    sync.start()
    _candle("BTC", day(1), 100.0)
    _candle("ETH", day(1), 10.0)
    _prediction(day(2), realized=0.05)
    sync.save()
    with pg.connection() as c:
        c.execute("UPDATE pm_predictions SET realized_return=0.07")  # a stored outcome is final
    with get_conn() as conn:
        conn.execute("UPDATE pm_predictions SET realized_return=0.01")
        conn.execute("DELETE FROM ohlcv_daily WHERE symbol='ETH'")
        conn.execute("UPDATE ohlcv_daily SET fetched_at='2099-01-01T00:00:00Z'")
    assert sync.save()["rows_written"] == {}
    _candle("BTC", day(1), 101.0)
    assert sync.save()["rows_written"] == {"ohlcv_daily": 1}
    assert {(r["symbol"], r["close"]) for r in _remote("SELECT symbol, close FROM ohlcv_daily")} == {("BTC", 101.0), ("ETH", 10.0)}
    assert _remote("SELECT realized_return AS x FROM pm_predictions")[0]["x"] == 0.07


def test_two_runs_in_the_same_second_do_not_block_saving(postgres, temp_db):
    sync.start()
    with get_conn() as conn:
        for status in ("error", "ok"):
            conn.execute("INSERT INTO job_runs(job,trigger,started_at,status) VALUES ('predict','api',?,?)", (day(0) + "T01:00:00Z", status))
    assert sync.save()["status"] == "ok" and _remote("SELECT status FROM job_runs") == [{"status": "ok"}]


def test_site_starts_without_the_database_and_restores_before_saving(postgres, temp_db, tmp_path, monkeypatch):
    sync.start()
    _candle("BTC", day(1), 100.0)
    sync.save()
    _wipe_disk(tmp_path, "second")
    real = pg.connection

    def broken():
        raise pg.Unavailable("OperationalError")
    monkeypatch.setattr(pg, "connection", broken)
    monkeypatch.setattr(sync.time, "sleep", lambda s: None)
    sync.start()
    assert sync.status()["ok"] is False
    _candle("ETH", day(1), 10.0)
    monkeypatch.setattr(pg, "connection", real)
    assert sync.save()["status"] == "ok"
    assert {r[0] for r in _local("SELECT symbol FROM ohlcv_daily")} == {"BTC", "ETH"}
    assert len(_remote("SELECT 1 AS x FROM ohlcv_daily")) == 2


def test_new_bundle_adds_rows_and_never_replaces_saved_ones(postgres, temp_db):
    sync.install_triggers()
    with get_conn() as conn:
        conn.execute("UPDATE _sync_meta SET paused=1")
    _candle("BTC", day(1), 100.0)
    _candle("ETH", day(1), 10.0)
    with get_conn() as conn:
        conn.execute("UPDATE _sync_meta SET paused=0")
    with pg.connection() as c:
        c.execute("""INSERT INTO ohlcv_daily(symbol,date,provider,pair,quote_currency,open,high,low,close,fetched_at)
                     VALUES ('BTC',?,'binance','X','USDT',1,1,1,99.0,'x')""", (day(1),))
    set_state("seed_restored", json.dumps({"bundle": "b1", "candles_through": day(1)}))
    sync.start()
    assert {(r["symbol"], r["close"]) for r in _remote("SELECT symbol, close FROM ohlcv_daily")} == {("BTC", 99.0), ("ETH", 10.0)}
    assert _remote("SELECT value FROM app_state WHERE key='bundle_saved'")[0]["value"] == "b1" and _queue() == set()


def test_copy_script_is_complete_repeatable_and_respects_existing_accounts(postgres, temp_db, monkeypatch, capsys):
    from app.services import auth
    from scripts import migrate_to_postgres as m
    patch_settings(monkeypatch, scrypt_n=2**12)
    _candle("BTC", day(1), 0.1 + 0.2)  # exact to the last digit
    _text("Bitcoin rises", day(1), 1 / 3)
    _prediction(day(2))
    with get_conn() as conn:
        for uid, mail in ((7, "mine@example.com"), (9, "taken@example.com")):
            conn.execute("INSERT INTO users(id,email,password_hash,created_at) VALUES (?,?,?,'x')", (uid, mail, auth.hash_password(PW)))
            conn.execute("INSERT INTO watchlist VALUES (?, 'SOL', 'x')", (uid,))
        conn.execute("INSERT INTO user_preferences VALUES (7, '{\"theme\": \"dark\"}', 'x')")
        conn.execute("INSERT INTO sessions VALUES ('hash', 7, 'c', 'x', 'x', 'x')")
    before = temp_db.read_bytes()
    auth.register("taken@example.com", "another password 1", "Production")
    assert m.main(["--source", str(temp_db)]) == 0
    assert "Nothing is written" in capsys.readouterr().out and _remote("SELECT 1 AS x FROM ohlcv_daily") == []
    assert m.main(["--source", str(temp_db), "--apply"]) == 0
    assert len(_remote("SELECT 1 AS x FROM users")) == 1  # accounts only on request
    assert m.main(["--source", str(temp_db), "--apply", "--include-accounts"]) == 0
    out = capsys.readouterr().out
    assert "identical" in out and "test:test" not in out and "password" not in out.lower()
    assert m.main(["--source", str(temp_db), "--apply", "--include-accounts"]) == 0  # again: nothing new
    assert len(_remote("SELECT 1 AS x FROM users")) == 2 and len(_remote("SELECT 1 AS x FROM text_records")) == 1
    assert auth.authenticate("mine@example.com", PW)["email"] == "mine@example.com"
    assert auth.authenticate("taken@example.com", "another password 1")["display_name"] == "Production"
    own = _remote("SELECT p.prefs_json, w.symbol FROM users u JOIN user_preferences p ON p.user_id=u.id JOIN watchlist w ON w.user_id=u.id WHERE u.email=?", ("mine@example.com",))
    assert own == [{"prefs_json": '{"theme": "dark"}', "symbol": "SOL"}]
    assert _remote("SELECT 1 AS x FROM sessions") == []
    assert auth.register("next@example.com", PW, None)["id"] not in {r["id"] for r in _remote("SELECT id FROM users WHERE email <> 'next@example.com'")}
    assert temp_db.read_bytes() == before  # the source is untouched


# ── Rows without synced_at (bundle rows and the one-time copy) ─────────────

def _live_site_data():
    """What the old live site had collected and the copy script took over."""
    _candle("BTC", day(2), 100.0)
    _text("Copied headline", day(3), 0.4)
    _text("Copied old story", day(200), 0.3)  # outside the 45-day window
    _prediction(day(5), realized=0.02)
    with get_conn() as conn:
        conn.execute("INSERT INTO daily_sentiment(symbol,date,engine,n_records,n_news,n_social,sent_mean,computed_at) VALUES ('BTC',?,'vader',3,3,0,0.4,'x')", (day(3),))
        conn.execute("INSERT INTO job_runs(job,trigger,started_at,status) VALUES ('predict','scheduler',?,'ok')", (day(1) + "T02:00:00Z",))
        conn.execute("""INSERT INTO market_snapshots(symbol,provider,fetched_at,price_usd) VALUES ('BTC','coingecko',?,100.0)""", (day(1) + "T03:00:00Z",))


def _copy_to_postgres(db_path):
    from scripts import migrate_to_postgres as m
    assert m.main(["--source", str(db_path), "--apply"]) == 0
    pg.close()


def _counts():
    return {t: _local(f"SELECT COUNT(*) FROM {t}")[0][0] for t in
            ("ohlcv_daily", "text_records", "text_assets", "sentiment_scores", "daily_sentiment", "pm_predictions", "job_runs", "market_snapshots")}


def test_copied_rows_without_synced_at_return_after_a_restart(postgres, temp_db, tmp_path):
    _live_site_data()
    _copy_to_postgres(temp_db)
    copied = _remote("SELECT COUNT(*) AS n FROM ohlcv_daily WHERE synced_at IS NULL")[0]["n"]
    assert copied == 1 and _remote("SELECT COUNT(*) AS n FROM text_records WHERE synced_at IS NOT NULL")[0]["n"] == 0
    _wipe_disk(tmp_path, "after-release")  # new code, empty disk, no bundle
    _text("Takes the first id here", day(4))  # so local ids differ from PostgreSQL's
    sync.start()
    assert _local("SELECT symbol, close FROM ohlcv_daily") == [("BTC", 100.0)]
    assert _local("""SELECT t.title, a.symbol, s.score FROM text_records t JOIN text_assets a ON a.text_id=t.id
                     JOIN sentiment_scores s ON s.text_id=t.id WHERE t.title='Copied headline'""") == [("Copied headline", "BTC", 0.4)]
    assert _local("SELECT COUNT(*) FROM text_records WHERE title='Copied old story'") == [(0,)]  # outside the window, as before
    assert _local("SELECT realized_return FROM pm_predictions") == [(0.02,)]
    assert _local("SELECT n_records FROM daily_sentiment") == [(3,)]
    assert _local("SELECT job FROM job_runs") == [("predict",)] and _local("SELECT price_usd FROM market_snapshots") == [(100.0,)]
    report = sync.status()["restored"]
    assert report["not_synced"]["ohlcv_daily"] == 1 and report["not_synced"]["text_records"] == 1
    assert ("ohlcv_daily", 0) not in _queue()  # restoring is not a change
    # nothing was written for them in PostgreSQL: no invented time
    assert _remote("SELECT COUNT(*) AS n FROM ohlcv_daily WHERE synced_at IS NOT NULL")[0]["n"] == 0
    assert _remote("SELECT COUNT(*) AS n FROM text_records WHERE synced_at IS NOT NULL")[0]["n"] == 0


def test_rows_with_and_without_synced_at_both_return_across_restarts(postgres, temp_db, tmp_path):
    _live_site_data()
    _copy_to_postgres(temp_db)
    _wipe_disk(tmp_path, "first")
    sync.start()
    _candle("ETH", day(1), 10.0)  # saved by the new code: synced_at set
    with get_conn() as conn:  # a new score for a copied headline: the row is saved, its headline is not
        tid = conn.execute("SELECT id FROM text_records WHERE title='Copied headline'").fetchone()["id"]
        conn.execute("INSERT INTO sentiment_scores(text_id,engine,score,label,scored_at) VALUES (?,'finbert',0.9,'positive','x')", (tid,))
    assert sync.save()["status"] == "ok"
    assert _remote("SELECT COUNT(*) AS n FROM ohlcv_daily WHERE synced_at IS NOT NULL")[0]["n"] == 1
    before = _counts()
    for name in ("second", "third"):
        _wipe_disk(tmp_path, name)
        sync.start()
        assert _counts() == before, name
    assert {r for r in _local("SELECT symbol, close FROM ohlcv_daily")} == {("BTC", 100.0), ("ETH", 10.0)}
    assert set(_local("""SELECT s.engine, s.score FROM sentiment_scores s JOIN text_records t ON t.id=s.text_id
                         WHERE t.title='Copied headline'""")) == {("vader", 0.4), ("finbert", 0.9)}


def test_rows_the_bundle_already_has_are_neither_downloaded_nor_duplicated(postgres, temp_db, tmp_path):
    _live_site_data()
    _copy_to_postgres(temp_db)
    _wipe_disk(tmp_path, "with-bundle")
    # the bundle has the same rows, one candle in its own version (written before start(), like seed.restore)
    _candle("BTC", day(2), 101.0)
    _text("Copied headline", day(3), 0.4)
    _prediction(day(5), realized=0.02)
    with get_conn() as conn:
        conn.execute("INSERT INTO job_runs(job,trigger,started_at,status) VALUES ('predict','scheduler',?,'ok')", (day(1) + "T02:00:00Z",))
    sync.start()
    report = sync.status()["restored"]
    assert "ohlcv_daily" not in report["not_synced"] and "text_records" not in report["not_synced"]
    assert "pm_predictions" not in report["not_synced"] and "job_runs" not in report["not_synced"]
    assert _local("SELECT close FROM ohlcv_daily") == [(101.0,)]  # the local version stays, one row only
    assert _local("SELECT COUNT(*) FROM text_records WHERE title='Copied headline'") == [(1,)]
    assert _local("SELECT COUNT(*) FROM job_runs") == [(1,)] and _local("SELECT COUNT(*) FROM pm_predictions") == [(1,)]
    assert _local("SELECT COUNT(*) FROM market_snapshots") == [(1,)] and report["not_synced"]["market_snapshots"] == 1
    assert _remote("SELECT close FROM ohlcv_daily")[0]["close"] == 100.0  # PostgreSQL unchanged


def test_a_failed_restore_writes_nothing_and_is_repeated_before_saving(postgres, temp_db, tmp_path, monkeypatch):
    _live_site_data()
    _copy_to_postgres(temp_db)
    _wipe_disk(tmp_path, "second")
    real, calls = sync._unsynced_rows, []

    def fails_midway(cur, t, *a):
        calls.append(t.name)
        if t.name == "text_records":  # candles were already downloaded by then
            raise pg.Unavailable("OperationalError")
        return real(cur, t, *a)
    monkeypatch.setattr(sync, "_unsynced_rows", fails_midway)
    monkeypatch.setattr(sync.time, "sleep", lambda s: None)
    sync.start()
    assert "ohlcv_daily" in calls and sync.status()["ok"] is False and sync._restored is False
    assert _counts() == {t: 0 for t in _counts()}  # nothing half-restored
    monkeypatch.setattr(sync, "_unsynced_rows", real)
    _candle("ETH", day(1), 10.0)
    assert sync.save()["status"] == "ok"  # restores first, then saves
    assert {r[0] for r in _local("SELECT symbol FROM ohlcv_daily")} == {"BTC", "ETH"}
    assert _local("SELECT COUNT(*) FROM text_records WHERE title='Copied headline'") == [(1,)]


def test_unreachable_server_raises_unavailable_without_details(monkeypatch, caplog):
    pytest.importorskip("psycopg")
    patch_settings(monkeypatch, database_url="postgresql://someone:topsecret@127.0.0.1:1/x")
    monkeypatch.setattr(pg, "WAIT_SECONDS", 1)
    with pytest.raises(pg.Unavailable) as err, pg.connection():
        pass
    pg.close()
    assert "topsecret" not in str(err.value) + caplog.text
    for wrong in ("postgresql://someone:topsecret@host/x?nonsense=1", "psql 'postgresql://someone:topsecret@host/x'"):
        with pytest.raises(pg.Unavailable) as err:
            pg._conninfo(wrong)
        assert "topsecret" not in str(err.value) and err.value.__cause__ is None


def test_tls_is_required_for_remote_servers():
    pytest.importorskip("psycopg")
    assert "sslmode=require" in pg._conninfo("postgresql://u@db.example.com/x")
    assert "sslmode=require" in pg._conninfo("postgresql://u@db.example.com/x?sslmode=disable")
    assert "sslmode" not in pg._conninfo("postgresql://u@127.0.0.1/x")
