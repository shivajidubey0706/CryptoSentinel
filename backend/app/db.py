"""SQLite storage. One file, no server, created on first use.

Raw text, per-text sentiment scores and daily aggregates live in separate
tables, and forecasts are append-only (realised returns are filled in later,
never overwritten), so every number on the dashboard can be traced back."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from app.config import ASSET_REGISTRY, settings

_db_path: Path = settings.database_path
_init_lock = threading.Lock()
_initialised: set[str] = set()

MIGRATIONS: list[str] = [
    # 1 — initial schema
    """
    CREATE TABLE IF NOT EXISTS assets (
        symbol TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        coingecko_id TEXT,
        binance_symbol TEXT,
        active INTEGER NOT NULL DEFAULT 1
    );

    -- One row per asset, UTC day and source. Daily bars are only stored for
    -- completed UTC days; the running day is never written.
    CREATE TABLE IF NOT EXISTS market_prices (
        symbol TEXT NOT NULL REFERENCES assets(symbol),
        date TEXT NOT NULL,              -- YYYY-MM-DD, UTC day the bar closes
        open REAL, high REAL, low REAL,
        close REAL NOT NULL,
        volume_usd REAL,
        market_cap_usd REAL,
        source TEXT NOT NULL,            -- coinmetrics_sample | coingecko | binance | csv
        fetched_at TEXT NOT NULL,
        UNIQUE (symbol, date, source)
    );
    CREATE INDEX IF NOT EXISTS ix_prices_symbol_date ON market_prices(symbol, date);

    CREATE TABLE IF NOT EXISTS text_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source TEXT NOT NULL,            -- e.g. cryptopanic_sample, rss:cointelegraph.com
        source_domain TEXT,
        source_type TEXT NOT NULL,       -- news | social
        external_id TEXT,
        published_at TEXT NOT NULL,      -- ISO-8601 UTC
        published_date TEXT NOT NULL,    -- UTC day used for aggregation
        title TEXT NOT NULL,
        body TEXT,
        clean_text TEXT NOT NULL,
        url TEXT,
        votes_positive INTEGER,
        votes_negative INTEGER,
        content_hash TEXT NOT NULL UNIQUE,   -- exact duplicate guard
        template_hash TEXT NOT NULL,         -- digits stripped, for bot-template detection
        excluded_reason TEXT,                -- NULL = eligible
        collected_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_text_date ON text_records(published_date);
    CREATE INDEX IF NOT EXISTS ix_text_template ON text_records(template_hash);
    CREATE UNIQUE INDEX IF NOT EXISTS ux_text_source_ext ON text_records(source, external_id)
        WHERE external_id IS NOT NULL;

    CREATE TABLE IF NOT EXISTS text_assets (
        text_id INTEGER NOT NULL REFERENCES text_records(id) ON DELETE CASCADE,
        symbol TEXT NOT NULL REFERENCES assets(symbol),
        method TEXT NOT NULL,            -- tag (provided by source) | keyword
        UNIQUE (text_id, symbol)
    );
    CREATE INDEX IF NOT EXISTS ix_text_assets_symbol ON text_assets(symbol);

    CREATE TABLE IF NOT EXISTS sentiment_scores (
        text_id INTEGER NOT NULL REFERENCES text_records(id) ON DELETE CASCADE,
        engine TEXT NOT NULL,
        score REAL NOT NULL,             -- [-1, 1]
        p_pos REAL, p_neu REAL, p_neg REAL,
        label TEXT NOT NULL,             -- positive | neutral | negative
        scored_at TEXT NOT NULL,
        UNIQUE (text_id, engine)
    );

    CREATE TABLE IF NOT EXISTS daily_sentiment (
        symbol TEXT NOT NULL,
        date TEXT NOT NULL,
        engine TEXT NOT NULL,
        n_records INTEGER NOT NULL,
        n_news INTEGER NOT NULL,
        n_social INTEGER NOT NULL,
        sent_mean REAL,                  -- NULL when n_records = 0 (missing, not neutral)
        sent_std REAL,
        pos_prop REAL, neu_prop REAL, neg_prop REAL,
        sent_news REAL, sent_social REAL,
        computed_at TEXT NOT NULL,
        UNIQUE (symbol, date, engine)
    );

    CREATE TABLE IF NOT EXISTS feature_snapshots (
        run_id TEXT NOT NULL,
        symbol TEXT NOT NULL,
        date TEXT NOT NULL,
        features_json TEXT NOT NULL,
        UNIQUE (run_id, symbol, date)
    );

    CREATE TABLE IF NOT EXISTS model_runs (
        run_id TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL,            -- running | completed | failed
        data_mode TEXT NOT NULL,
        engine TEXT NOT NULL,
        config_json TEXT NOT NULL,
        summary_json TEXT,
        message TEXT
    );

    -- Per (run, asset, horizon) evaluation results
    CREATE TABLE IF NOT EXISTS model_evaluations (
        run_id TEXT NOT NULL REFERENCES model_runs(run_id),
        symbol TEXT NOT NULL,
        horizon INTEGER NOT NULL,
        selected_model TEXT,
        data_start TEXT, data_end TEXT,
        metrics_json TEXT NOT NULL,
        UNIQUE (run_id, symbol, horizon)
    );

    -- Walk-forward out-of-sample predictions (validation + test segments)
    CREATE TABLE IF NOT EXISTS backtest_predictions (
        run_id TEXT NOT NULL,
        symbol TEXT NOT NULL,
        horizon INTEGER NOT NULL,
        model_name TEXT NOT NULL,
        date TEXT NOT NULL,              -- feature date t (prediction made at close of t)
        segment TEXT NOT NULL,           -- validation | test
        regime TEXT,                     -- high_vol | low_vol
        y_true REAL NOT NULL,
        y_pred REAL NOT NULL,
        UNIQUE (run_id, symbol, horizon, model_name, date)
    );
    CREATE INDEX IF NOT EXISTS ix_bt_lookup ON backtest_predictions(run_id, symbol, horizon);

    -- Forward-looking forecasts. Append-only.
    CREATE TABLE IF NOT EXISTS forecasts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL,
        symbol TEXT NOT NULL,
        horizon INTEGER NOT NULL,
        model_name TEXT NOT NULL,
        is_primary INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        feature_date TEXT NOT NULL,      -- data cutoff: close of this UTC day
        target_date TEXT NOT NULL,
        reference_price REAL NOT NULL,
        predicted_return REAL NOT NULL,
        lower_return REAL, upper_return REAL,
        interval_note TEXT,
        contributions_json TEXT,
        sentiment_available INTEGER NOT NULL,
        realized_return REAL,
        realized_at TEXT,
        UNIQUE (run_id, symbol, horizon, model_name, feature_date)
    );
    CREATE INDEX IF NOT EXISTS ix_forecasts_lookup ON forecasts(symbol, horizon, created_at);

    CREATE TABLE IF NOT EXISTS sentiment_engine_evaluations (
        evaluated_at TEXT NOT NULL,
        engine TEXT NOT NULL,
        segment TEXT NOT NULL,           -- validation | test
        n INTEGER NOT NULL,
        metrics_json TEXT NOT NULL,
        UNIQUE (engine, segment)
    );

    CREATE TABLE IF NOT EXISTS ingestion_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,              -- market | text | sentiment | aggregate | train
        source TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL,            -- ok | error | skipped
        n_fetched INTEGER DEFAULT 0,
        n_inserted INTEGER DEFAULT 0,
        message TEXT
    );

    CREATE TABLE IF NOT EXISTS app_state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
    # 2 — market platform: exchange OHLCV, market snapshots, provider health,
    #     job runs, price models, user accounts. Additive only.
    """
    -- Completed daily candles per exchange. Quote volume is in the pair's quote
    -- currency (USDT on Binance, USD on Coinbase); it is exchange volume, not
    -- market-wide volume and not "coins sold".
    CREATE TABLE IF NOT EXISTS ohlcv_daily (
        symbol TEXT NOT NULL,
        date TEXT NOT NULL,                  -- UTC day the candle covers (00:00–24:00)
        provider TEXT NOT NULL,              -- binance | coinbase
        pair TEXT NOT NULL,                  -- e.g. BTCUSDT, BTC-USD
        quote_currency TEXT NOT NULL,        -- USDT | USD
        open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
        base_volume REAL,                    -- coins traded on this exchange pair
        quote_volume REAL,                   -- quote currency traded on this exchange pair
        trade_count INTEGER,                 -- executed trades (Binance only)
        taker_buy_quote_volume REAL,         -- Binance only
        fetched_at TEXT NOT NULL,
        PRIMARY KEY (symbol, date, provider)
    );

    -- Market-wide snapshot from CoinGecko (aggregated across exchanges).
    CREATE TABLE IF NOT EXISTS market_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        symbol TEXT NOT NULL,
        provider TEXT NOT NULL,
        fetched_at TEXT NOT NULL,            -- when we received it
        provider_updated_at TEXT,            -- provider's own last_updated
        price_usd REAL, market_cap_usd REAL, market_cap_rank INTEGER, fdv_usd REAL,
        volume_24h_usd REAL, high_24h REAL, low_24h REAL,
        change_24h REAL, change_pct_24h REAL, change_pct_7d REAL,
        circulating_supply REAL, total_supply REAL, max_supply REAL,
        ath REAL, ath_date TEXT, image_url TEXT
    );
    CREATE INDEX IF NOT EXISTS ix_snap_symbol_time ON market_snapshots(symbol, fetched_at);

    -- Latest 24h rolling ticker per exchange pair (overwritten each refresh).
    CREATE TABLE IF NOT EXISTS exchange_tickers (
        symbol TEXT NOT NULL,
        provider TEXT NOT NULL,
        pair TEXT NOT NULL,
        quote_currency TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        window_close_at TEXT,
        last_price REAL NOT NULL,
        change_24h REAL, change_pct_24h REAL, high_24h REAL, low_24h REAL,
        base_volume_24h REAL, quote_volume_24h REAL, trade_count_24h INTEGER,
        PRIMARY KEY (symbol, provider)
    );

    CREATE TABLE IF NOT EXISTS provider_status (
        provider TEXT PRIMARY KEY,
        last_attempt_at TEXT,
        last_success_at TEXT,
        last_error_at TEXT,
        last_error TEXT,
        consecutive_failures INTEGER NOT NULL DEFAULT 0,
        last_latency_ms INTEGER
    );

    CREATE TABLE IF NOT EXISTS job_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job TEXT NOT NULL,                   -- quotes | snapshots | daily_refresh | backfill | train_price_models | predict
        trigger TEXT NOT NULL,               -- scheduler | cli | api
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL,                -- running | ok | partial | error
        n_inserted INTEGER DEFAULT 0,
        n_updated INTEGER DEFAULT 0,
        details_json TEXT,
        error TEXT
    );
    CREATE INDEX IF NOT EXISTS ix_job_runs_job ON job_runs(job, started_at);

    -- One row per trained (version, symbol, horizon) price model.
    CREATE TABLE IF NOT EXISTS pm_models (
        version TEXT NOT NULL,
        symbol TEXT NOT NULL,
        horizon INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL,                -- ok | skipped
        reason TEXT,
        regressor TEXT, classifier TEXT,     -- selected on validation
        artifact_path TEXT,
        metadata_json TEXT NOT NULL,         -- data ranges, features, params, sources
        metrics_json TEXT,
        is_active INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (version, symbol, horizon)
    );

    -- Walk-forward out-of-sample predictions behind the reported metrics.
    CREATE TABLE IF NOT EXISTS pm_oos (
        version TEXT NOT NULL,
        symbol TEXT NOT NULL,
        horizon INTEGER NOT NULL,
        date TEXT NOT NULL,
        segment TEXT NOT NULL,               -- validation | test
        y_true REAL NOT NULL,
        preds_json TEXT NOT NULL,            -- {model_name: value}
        PRIMARY KEY (version, symbol, horizon, date)
    );

    -- Forward-looking predictions from the active model. Append-only;
    -- realised values are filled in once the target day closes.
    CREATE TABLE IF NOT EXISTS pm_predictions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        version TEXT NOT NULL,
        symbol TEXT NOT NULL,
        horizon INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        feature_date TEXT NOT NULL,          -- data cutoff: close of this UTC day
        target_date TEXT NOT NULL,
        reference_price REAL NOT NULL,
        predicted_return REAL NOT NULL,
        lower_return REAL, upper_return REAL,
        p_up REAL,
        regressor TEXT NOT NULL, classifier TEXT,
        realized_return REAL, realized_at TEXT,
        UNIQUE (version, symbol, horizon, feature_date)
    );
    CREATE INDEX IF NOT EXISTS ix_pm_pred_lookup ON pm_predictions(symbol, horizon, feature_date);

    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT NOT NULL UNIQUE,          -- lower-cased
        password_hash TEXT NOT NULL,
        display_name TEXT,
        created_at TEXT NOT NULL,
        last_login_at TEXT,
        failed_logins INTEGER NOT NULL DEFAULT 0,
        locked_until TEXT
    );

    -- Server-side sessions. Only a SHA-256 hash of the cookie value is stored.
    CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        csrf_token TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS ix_sessions_user ON sessions(user_id);

    CREATE TABLE IF NOT EXISTS password_resets (
        token_hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        used_at TEXT
    );

    CREATE TABLE IF NOT EXISTS watchlist (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        symbol TEXT NOT NULL,
        added_at TEXT NOT NULL,
        PRIMARY KEY (user_id, symbol)
    );

    CREATE TABLE IF NOT EXISTS user_preferences (
        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        prefs_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
    # 3: reachability probes, recorded separately from data fetches, so the
    #    status page can tell "host reachable" from "last data received".
    """
    ALTER TABLE provider_status ADD COLUMN last_probe_at TEXT;
    ALTER TABLE provider_status ADD COLUMN last_probe_ok INTEGER;
    ALTER TABLE provider_status ADD COLUMN last_probe_ms INTEGER;
    ALTER TABLE provider_status ADD COLUMN last_probe_error TEXT;
    """,
    # 4: which UTC days a news archive was asked for, and how many headlines of
    #    any topic it had. Few or none means a hole in the archive, not "no news".
    """
    CREATE TABLE IF NOT EXISTS text_coverage (
        date TEXT NOT NULL,
        source TEXT NOT NULL,
        n_fetched INTEGER NOT NULL,
        collected_at TEXT NOT NULL,
        PRIMARY KEY (date, source)
    );
    CREATE INDEX IF NOT EXISTS ix_text_url ON text_records(url);
    """,
]


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def set_database_path(path: Path | str) -> None:
    """Used by tests and the CLI to point at a different file."""
    global _db_path
    _db_path = Path(path)


def database_path() -> Path:
    return _db_path


def _connect() -> sqlite3.Connection:
    _db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_db_path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def init_db() -> None:
    key = str(_db_path)
    with _init_lock:
        conn = _connect()
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
            row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
            current = row["v"] or 0
            for version, sql in enumerate(MIGRATIONS, start=1):
                if version > current:
                    conn.executescript(sql)
                    conn.execute("INSERT INTO schema_version(version) VALUES (?)", (version,))
            for asset in ASSET_REGISTRY.values():
                conn.execute(
                    """INSERT INTO assets(symbol, name, coingecko_id, binance_symbol, active)
                       VALUES (?,?,?,?,1)
                       ON CONFLICT(symbol) DO UPDATE SET name=excluded.name,
                         coingecko_id=excluded.coingecko_id, binance_symbol=excluded.binance_symbol""",
                    (asset.symbol, asset.name, asset.coingecko_id, asset.binance_symbol),
                )
            if current == 0:  # shows how old the storage is, i.e. whether the host keeps the disk
                conn.execute("INSERT OR IGNORE INTO app_state(key, value) VALUES ('database_created_at', ?)", (utc_now(),))
            conn.commit()
            _initialised.add(key)
        finally:
            conn.close()


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    if str(_db_path) not in _initialised:
        init_db()
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def get_account_conn():
    """Where users, sessions, watchlists and preferences live: PostgreSQL when
    DATABASE_URL is set, otherwise the local file. Raises pg.Unavailable
    rather than falling back, so an account is never created on a disk that
    the next restart wipes."""
    from app import pg

    if not pg.enabled():
        with get_conn() as conn:
            yield conn
        return
    with pg.connection() as conn:
        yield conn


def get_state(key: str, default: str | None = None) -> str | None:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_state(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO app_state(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


class IngestionLog:
    """Context manager that records one ingestion/training step in ingestion_log."""

    def __init__(self, kind: str, source: str):
        self.kind, self.source = kind, source
        self.n_fetched = 0
        self.n_inserted = 0
        self.message: str | None = None
        self.status = "ok"
        self._id: int | None = None

    def __enter__(self) -> "IngestionLog":
        with get_conn() as conn:
            cur = conn.execute(
                "INSERT INTO ingestion_log(kind, source, started_at, status) VALUES (?,?,?,?)",
                (self.kind, self.source, utc_now(), "running"),
            )
            self._id = cur.lastrowid
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc is not None:
            self.status = "error"
            self.message = f"{type(exc).__name__}: {exc}"[:500]
        with get_conn() as conn:
            conn.execute(
                """UPDATE ingestion_log SET finished_at=?, status=?, n_fetched=?, n_inserted=?, message=?
                   WHERE id=?""",
                (utc_now(), self.status, self.n_fetched, self.n_inserted, self.message, self._id),
            )
        return False  # never swallow
