"""Copies a SQLite database into the permanent PostgreSQL database (Neon).

Run it on your own computer, from the backend/ folder. Set DATABASE_URL only
in that terminal; never put it in a file that Git tracks.

    python scripts/migrate_to_postgres.py                              # shows what would happen, writes nothing
    python scripts/migrate_to_postgres.py --apply                      # copies everything except accounts
    python scripts/migrate_to_postgres.py --apply --include-accounts   # also users, watchlists, preferences

- The SQLite file is opened read-only.
- Rows that already exist in PostgreSQL always win. Nothing is updated or deleted.
- It can be interrupted and run again; only missing rows are added.
- Afterwards every copied row is compared inside PostgreSQL, so almost nothing
  has to be downloaded.
- Passwords are copied as the salted scrypt hashes they are stored as.
  Sessions and password-reset links are not copied: sign in again.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import pg  # noqa: E402
from app.db import MIGRATIONS, database_path  # noqa: E402
from app.services import sync  # noqa: E402

ONCE = {  # copied here only; see app/services/sync.py
    "assets": ("symbol",), "market_prices": ("symbol", "date", "source"),
    "feature_snapshots": ("run_id", "symbol", "date"),
    "backtest_predictions": ("run_id", "symbol", "horizon", "model_name", "date"),
    "pm_oos": ("version", "symbol", "horizon", "date")}
ORDER = {"assets": ("symbol",)} | {t.name: t.key for t in sync.TABLES} | ONCE
ACCOUNT_TABLES = ("users", "watchlist", "user_preferences")
NOT_COPIED = {"schema_version": "each database counts its own migrations", "sessions": "sign in again",
              "password_resets": "links expire within the hour"}


def open_source(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise SystemExit(f"No SQLite file at {path}")
    conn = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    have = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()["v"]
    if have != len(MIGRATIONS):
        raise SystemExit(f"This file has schema version {have}, the app needs {len(MIGRATIONS)}. Open it once with the current app first.")
    return conn


def different(cur, table: str, cols: list[str], key: tuple[str, ...]) -> int:
    """Copied rows without an identical row in PostgreSQL."""
    tmp = f"_in_{table}"
    join, prefix = "", lambda c: f"t.{c}"
    if table in sync.CHILDREN:
        join = " JOIN text_records r ON r.id = t.text_id"
        prefix = lambda c: "r.content_hash" if c == "content_hash" else f"t.{c}"  # noqa: E731
    same = " AND ".join([f"{prefix(k)} = i.{k}" for k in key]
                        + [f"{prefix(c)} IS NOT DISTINCT FROM i.{c}" for c in cols if c not in key])
    cur.execute(f"SELECT COUNT(*) AS n FROM {tmp} i WHERE NOT EXISTS (SELECT 1 FROM {table} t{join} WHERE {same})")
    return cur.fetchone()["n"]


def copy_table(src: sqlite3.Connection, table: str, key: tuple[str, ...]) -> dict:
    cols = sync.transfer_columns(src, table)
    n = src.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
    with pg.connection() as remote, remote.raw.cursor() as cur:
        sync.load(cur, table, cols, (tuple(r) for r in src.execute(sync.select_local(src, table))))
        cur.execute(f"SELECT COUNT(*) AS n FROM _in_{table}")
        loaded = cur.fetchone()["n"]
        if loaded != n:
            raise RuntimeError(f"{table}: {n} rows read but {loaded} received")
        cur.execute(f"CREATE INDEX ON _in_{table} ({', '.join(key)})")
        cur.execute(f"ANALYZE _in_{table}")
        added = sync.merge(cur, table, cols, key, has_synced=table not in ONCE)
        cur.execute(f"ANALYZE {table}") if added else None
        return {"rows": n, "added": added, "different": different(cur, table, cols, key)}


def copy_accounts(src: sqlite3.Connection) -> dict:
    """Matched by e-mail address. An account that already exists keeps its
    password, name and settings; only missing watchlist entries are added."""
    out = {"accounts": 0, "added": 0, "already_there": 0, "watchlist_added": 0, "preferences_added": 0, "missing_after": 0}
    for u in src.execute("SELECT * FROM users ORDER BY id").fetchall():
        out["accounts"] += 1
        with pg.connection() as remote:
            row = remote.execute(
                """INSERT INTO users(email, password_hash, display_name, created_at, last_login_at, failed_logins, locked_until)
                   VALUES (?,?,?,?,?,?,?) ON CONFLICT (email) DO NOTHING RETURNING id""",
                tuple(u[c] for c in ("email", "password_hash", "display_name", "created_at", "last_login_at", "failed_logins", "locked_until"))).fetchone()
            out["added" if row else "already_there"] += 1
            uid = (row or remote.execute("SELECT id FROM users WHERE email=?", (u["email"],)).fetchone())["id"]
            items = src.execute("SELECT symbol, added_at FROM watchlist WHERE user_id=?", (u["id"],)).fetchall()
            for w in items:
                out["watchlist_added"] += remote.execute("INSERT INTO watchlist(user_id, symbol, added_at) VALUES (?,?,?) ON CONFLICT DO NOTHING",
                                                         (uid, w["symbol"], w["added_at"])).rowcount
            prefs = src.execute("SELECT prefs_json, updated_at FROM user_preferences WHERE user_id=?", (u["id"],)).fetchone()
            if prefs:
                out["preferences_added"] += remote.execute("INSERT INTO user_preferences(user_id, prefs_json, updated_at) VALUES (?,?,?) ON CONFLICT DO NOTHING",
                                                           (uid, prefs["prefs_json"], prefs["updated_at"])).rowcount
            have = {r["symbol"] for r in remote.execute("SELECT symbol FROM watchlist WHERE user_id=?", (uid,)).fetchall()}
            stored = remote.execute("SELECT 1 AS x FROM user_preferences WHERE user_id=?", (uid,)).fetchone()
            out["missing_after"] += len({w["symbol"] for w in items} - have) + (1 if prefs and not stored else 0)
    return out


def preview(src: sqlite3.Connection, accounts: bool) -> None:
    print("Nothing is written without --apply. This would be copied:\n")
    for table in (*ORDER, *(ACCOUNT_TABLES if accounts else ())):
        print(f"  {table:30s} {src.execute(f'SELECT COUNT(*) AS n FROM {table}').fetchone()['n']:>8,} rows")
    if not accounts:
        n = src.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
        print(f"\n{n} account(s) stay out. Add --include-accounts to copy them.")
    for table, why in NOT_COPIED.items():
        print(f"  {table:30s} not copied: {why}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", type=Path, default=None, help="SQLite file (default: the app's database)")
    p.add_argument("--apply", action="store_true", help="really write to PostgreSQL")
    p.add_argument("--include-accounts", action="store_true", help="also copy users, watchlists and preferences")
    args = p.parse_args(argv)
    src = open_source(args.source or database_path())
    try:
        if not args.apply:
            preview(src, args.include_accounts)
            return 0
        if not pg.enabled():
            raise SystemExit("Set DATABASE_URL in this terminal first.")
        failed = False
        print(f"Copying to {pg.host()}\n")
        for table, key in ORDER.items():
            r = copy_table(src, table, key)
            failed |= r["different"] > 0
            print(f"  {table:30s} {r['rows']:>8,} rows, {r['added']:>8,} added, {r['different']:>6,} differ", flush=True)
        if args.include_accounts:
            a = copy_accounts(src)
            failed |= a["missing_after"] > 0
            print(f"  accounts: {a}")
        with pg.connection() as remote:
            size = remote.execute("SELECT pg_database_size(current_database()) AS b").fetchone()["b"]
        print(f"\nDatabase size now: {size / 1e6:.0f} MB")
        if failed:
            print("Some rows differ from the file. That is expected where PostgreSQL already had its own version: existing rows win.")
            return 2
        print("Every copied row is present and identical.")
        return 0
    except pg.Unavailable as exc:
        raise SystemExit(f"PostgreSQL cannot be used: {exc}") from None
    finally:
        src.close()
        pg.close()


if __name__ == "__main__":
    raise SystemExit(main())
