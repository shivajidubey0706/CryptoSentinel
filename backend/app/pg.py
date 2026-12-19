"""PostgreSQL (Neon): the permanent store, used when DATABASE_URL is set.

Accounts are read and written here directly. Everything else is saved here by
app/services/sync.py and served from the local SQLite copy.

- The connection string is a secret. It is never logged, and errors passed on
  from here name only the kind of failure.
- TLS is required for every host except this computer.
- The pool is small, keeps no idle connection (so Neon can sleep) and tests a
  connection before handing it out (so a connection Neon closed is replaced).
- There is no fallback: when the database cannot be reached, Unavailable is
  raised. Accounts are never written to a disk that a restart wipes.
"""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import BACKEND_DIR, settings

log = logging.getLogger("cryptosentinel.pg")
logging.getLogger("psycopg.pool").setLevel(logging.ERROR)

MIGRATIONS_DIR = BACKEND_DIR / "migrations" / "postgres"
POOL_MAX = 4
WAIT_SECONDS = 20           # includes the time Neon needs to wake up
MIGRATION_LOCK = 7_260_318  # any constant; only one process migrates at a time

_lock = threading.Lock()
_pool = None
_pool_url: str | None = None
_migrated = False


class Unavailable(RuntimeError):
    """The permanent database cannot be used right now."""


def enabled() -> bool:
    return bool(settings.database_url)


def _conninfo(url: str) -> str:
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    try:
        parts = conninfo_to_dict(url)
        local = parts.get("host") in {"localhost", "127.0.0.1", "::1"}
        extra = {} if local or parts.get("sslmode") in {"require", "verify-ca", "verify-full"} else {"sslmode": "require"}
        return make_conninfo(url, connect_timeout=10, **extra)
    except psycopg.Error:
        raise Unavailable("DATABASE_URL is not a valid PostgreSQL connection string") from None  # the original text repeats the URL


def host() -> str | None:
    """For messages: the server's name only."""
    from psycopg.conninfo import conninfo_to_dict
    return conninfo_to_dict(_conninfo(settings.database_url)).get("host")


def _get_pool():
    global _pool, _pool_url, _migrated
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool
    with _lock:
        if _pool is None or _pool_url != settings.database_url:
            if _pool is not None:
                _pool.close(timeout=2)
            # prepare_threshold=None: Neon's pooled address (PgBouncer) cannot keep prepared statements
            _pool = ConnectionPool(_conninfo(settings.database_url), min_size=0, max_size=POOL_MAX, max_idle=60, timeout=WAIT_SECONDS,
                                   reconnect_timeout=WAIT_SECONDS, check=ConnectionPool.check_connection, open=True,
                                   kwargs={"row_factory": dict_row, "prepare_threshold": None})
            _pool_url, _migrated = settings.database_url, False
        return _pool


def close() -> None:
    global _pool, _pool_url, _migrated
    with _lock:
        if _pool is not None:
            _pool.close(timeout=2)
        _pool, _pool_url, _migrated = None, None, False


class Conn:
    """The part of sqlite3's connection interface the account code uses."""

    def __init__(self, raw):
        self.raw = raw

    def execute(self, sql: str, params=()):
        return self.raw.execute(sql.replace("?", "%s"), params)


@contextmanager
def connection() -> Iterator[Conn]:
    """One transaction: committed at the end, rolled back on any exception."""
    import psycopg
    from psycopg_pool import PoolTimeout
    try:
        pool = _get_pool()
        _ensure_migrated(pool)
        with pool.connection() as raw:
            yield Conn(raw)
    except (psycopg.OperationalError, PoolTimeout) as exc:
        log.error("permanent database not usable: %s", type(exc).__name__)
        raise Unavailable(type(exc).__name__) from None


# ── Migrations ─────────────────────────────────────────────────────────────

def migration_files() -> list[tuple[int, Path]]:
    files = sorted((int(p.name.split("_")[0]), p) for p in MIGRATIONS_DIR.glob("*.sql"))
    if [n for n, _ in files] != list(range(1, len(files) + 1)):
        raise RuntimeError("PostgreSQL migrations must be numbered 1, 2, 3, ... without gaps")
    return files


def _ensure_migrated(pool) -> None:
    global _migrated
    if _migrated:
        return
    with pool.connection() as raw:
        migrate(raw)
    _migrated = True


def migrate(raw) -> list[int]:
    """Applies the missing migrations, each in its own transaction together
    with its version number, so a failed one leaves nothing behind."""
    applied = []
    raw.commit()
    for version, path in migration_files():
        with raw.transaction():
            raw.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
            raw.execute("CREATE TABLE IF NOT EXISTS schema_version (version BIGINT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())")
            if raw.execute("SELECT 1 FROM schema_version WHERE version=%s", (version,)).fetchone():
                continue
            raw.execute(path.read_text(encoding="utf-8"))
            raw.execute("INSERT INTO schema_version(version) VALUES (%s)", (version,))
        applied.append(version)
        log.info("PostgreSQL migration %d applied", version)
    return applied
