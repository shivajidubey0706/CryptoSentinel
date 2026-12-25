"""Job-run history and provider health.

Every refresh, backfill, training and prediction run writes one row to
job_runs (who started it, when, how many rows, what failed), and every
provider call updates provider_status, so the data-status page can show the
last successful and last failed run for each job and each source."""

from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from app.db import get_conn, utc_now

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def job_lock(name: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(name, threading.Lock())


class JobRun:
    def __init__(self, job: str, trigger: str):
        self.job, self.trigger = job, trigger
        self.n_inserted = 0
        self.n_updated = 0
        self.details: dict = {}
        self.status = "ok"
        self.error: str | None = None
        self.id: int | None = None

    def __enter__(self) -> "JobRun":
        with get_conn() as conn:
            self.id = conn.execute(
                "INSERT INTO job_runs(job, trigger, started_at, status) VALUES (?,?,?, 'running')",
                (self.job, self.trigger, utc_now()),
            ).lastrowid
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc is not None:
            self.status = "error"
            self.error = f"{type(exc).__name__}: {exc}"[:500]
        with get_conn() as conn:
            conn.execute(
                """UPDATE job_runs SET finished_at=?, status=?, n_inserted=?, n_updated=?, details_json=?, error=?
                   WHERE id=?""",
                (utc_now(), self.status, self.n_inserted, self.n_updated,
                 json.dumps(self.details, default=str)[:20000], self.error, self.id),
            )
        if self.job not in {"quotes", "snapshots"}:  # these run every minute; they are saved with the next job
            from app.services import sync
            sync.save_soon()
        return False


PAUSED_PROVIDERS = ("coingecko", "gdelt")  # callers leave these alone after an HTTP 429 (see cooldown_until)
COOLDOWN_BASE = 300     # wait after the first HTTP 429; doubles with each further one
COOLDOWN_CAP = 1800
_asked_until: dict[str, float] = {}  # provider → time until which it asked not to be called


def cooldown_text(until: float) -> str:
    return datetime.fromtimestamp(until, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cooldown_until(provider: str) -> float:
    """Unix time before which a provider that answered "too many requests"
    should be left alone; 0 when it may be called. Asking again at every page
    view keeps a rate limit active. Based on the stored status, so a restart
    does not forget it."""
    with get_conn() as conn:
        r = conn.execute("SELECT last_error_at, last_error, consecutive_failures AS n FROM provider_status WHERE provider=?", (provider,)).fetchone()
    if not r or not r["n"] or "HTTP 429" not in (r["last_error"] or ""):
        return 0.0
    since = datetime.fromisoformat(r["last_error_at"].replace("Z", "+00:00")).timestamp()
    wait = min(COOLDOWN_CAP, COOLDOWN_BASE * 2 ** min(r["n"] - 1, 10))
    until = max(since + wait, min(_asked_until.get(provider, 0.0), since + 24 * 3600))
    return until if until > time.time() else 0.0


@contextmanager
def provider_call(provider: str) -> Iterator[None]:
    """Times a provider call and records success or failure; re-raises."""
    started = time.perf_counter()
    now = utc_now()
    try:
        yield
    except Exception as exc:
        asked = getattr(exc, "retry_after", None)
        _asked_until[provider] = time.time() + asked if asked else 0.0
        with get_conn() as conn:
            conn.execute(
                """INSERT INTO provider_status(provider, last_attempt_at, last_error_at, last_error, consecutive_failures)
                   VALUES (?,?,?,?,1)
                   ON CONFLICT(provider) DO UPDATE SET last_attempt_at=excluded.last_attempt_at,
                     last_error_at=excluded.last_error_at, last_error=excluded.last_error,
                     consecutive_failures=provider_status.consecutive_failures + 1""",
                (provider, now, now, f"{type(exc).__name__}: {exc}"[:300]),
            )
        raise
    latency = int((time.perf_counter() - started) * 1000)
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO provider_status(provider, last_attempt_at, last_success_at, consecutive_failures, last_latency_ms)
               VALUES (?,?,?,0,?)
               ON CONFLICT(provider) DO UPDATE SET last_attempt_at=excluded.last_attempt_at,
                 last_success_at=excluded.last_success_at, consecutive_failures=0,
                 last_latency_ms=excluded.last_latency_ms""",
            (provider, now, utc_now(), latency),
        )


ABANDONED_AFTER = 3 * 3600  # no job runs this long; a 'running' row older than this lost its process


def close_abandoned_runs() -> int:
    """A process that is killed mid-job leaves its row at 'running' forever.
    Called at start-up so the history shows what really happened."""
    cutoff = datetime.fromtimestamp(time.time() - ABANDONED_AFTER, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with get_conn() as conn:
        return conn.execute(
            "UPDATE job_runs SET status='error', finished_at=?, error='interrupted: the server stopped during this run' "
            "WHERE status='running' AND started_at < ?", (utc_now(), cutoff)).rowcount


def last_runs() -> list[dict]:
    """Latest run, last success and last failure for each job."""
    with get_conn() as conn:
        jobs = [r["job"] for r in conn.execute("SELECT DISTINCT job FROM job_runs ORDER BY job").fetchall()]
        out = []
        for job in jobs:
            latest = conn.execute("SELECT * FROM job_runs WHERE job=? ORDER BY id DESC LIMIT 1", (job,)).fetchone()
            ok = conn.execute("SELECT finished_at, n_inserted, n_updated FROM job_runs WHERE job=? AND status='ok' ORDER BY id DESC LIMIT 1", (job,)).fetchone()
            bad = conn.execute("SELECT finished_at, error FROM job_runs WHERE job=? AND status IN ('error','partial') ORDER BY id DESC LIMIT 1", (job,)).fetchone()
            out.append({
                "job": job,
                "latest": {k: latest[k] for k in ("trigger", "started_at", "finished_at", "status", "n_inserted", "n_updated", "error")},
                "last_success": dict(ok) if ok else None,
                "last_failure": dict(bad) if bad else None,
            })
    return out


def recent_runs(limit: int = 30) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, job, trigger, started_at, finished_at, status, n_inserted, n_updated, error FROM job_runs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def record_probe(provider: str, ok: bool, latency_ms: int | None, error: str | None) -> None:
    """Reachability check result. Kept apart from data fetches: a reachable
    host is not the same as data having been received from it."""
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO provider_status(provider, last_probe_at, last_probe_ok, last_probe_ms, last_probe_error)
               VALUES (?,?,?,?,?)
               ON CONFLICT(provider) DO UPDATE SET last_probe_at=excluded.last_probe_at, last_probe_ok=excluded.last_probe_ok,
                 last_probe_ms=excluded.last_probe_ms, last_probe_error=excluded.last_probe_error""",
            (provider, utc_now(), int(ok), latency_ms, (error or "")[:300] or None),
        )


ROLES = {"binance": "primary: candles, prices, trade counts", "coinbase": "fallback: candles and prices",
         "coingecko": "market cap, supply, market-wide volume",
         "gdelt": "archive of news headlines; the RSS feeds are the main news source"}
RECENT_SECONDS = 2 * 3600       # an observation older than this says little about now
FAILING_AFTER = 3               # consecutive failed fetches → unavailable


def _age(ts: str | None, now: datetime) -> float | None:
    if not ts:
        return None
    return (now - datetime.fromisoformat(ts.replace("Z", "+00:00"))).total_seconds()


def classify(row: dict, now: datetime | None = None) -> dict:
    """Health label from the most recent real observation (a data fetch or a
    reachability probe), never from the mere existence of cached data:
      healthy      latest observation succeeded and is recent
      degraded     latest fetch failed, but the host answered or data arrived recently
      unavailable  repeated failures, or the latest probe failed with no recent success
      not_checked  no observation in the last RECENT_SECONDS (state unknown)"""
    now = now or datetime.now(timezone.utc)
    obs = []  # (age, ok, kind)
    if row.get("last_attempt_at"):
        obs.append((_age(row["last_attempt_at"], now), (row.get("consecutive_failures") or 0) == 0, "fetch"))
    if row.get("last_probe_at"):
        obs.append((_age(row["last_probe_at"], now), bool(row.get("last_probe_ok")), "probe"))
    if not obs:
        return {"health": "not_checked", "reason": "never contacted"}
    age, ok, kind = min(obs, key=lambda o: o[0])
    success_age = _age(row.get("last_success_at"), now)
    fails = row.get("consecutive_failures") or 0
    if age > RECENT_SECONDS:
        return {"health": "not_checked", "reason": f"no contact for {int(age // 3600)} h", "observed": kind}
    if ok and fails == 0:
        return {"health": "healthy", "reason": f"latest {kind} succeeded", "observed": kind}
    if ok:  # probe fine but the provider's latest data fetch failed
        fetch_age = _age(row.get("last_attempt_at"), now)
        if fetch_age is not None and fetch_age > RECENT_SECONDS:
            return {"health": "healthy", "reason": f"reachable now; its last data fetch, {int(fetch_age // 3600)} h ago, had failed", "observed": kind}
        return {"health": "degraded", "reason": "host reachable, but the latest data fetch failed", "observed": kind}
    if fails >= FAILING_AFTER or success_age is None or success_age > 24 * 3600:
        return {"health": "unavailable", "reason": f"latest {kind} failed" + (f" ({fails} fetches in a row)" if fails else ""), "observed": kind}
    return {"health": "degraded", "reason": f"latest {kind} failed; last success {int(success_age // 60)} min ago", "observed": kind}


def providers() -> list[dict]:
    now = datetime.now(timezone.utc)
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM provider_status ORDER BY provider").fetchall()]
    out = []
    for r in rows:
        until = cooldown_until(r["provider"]) if r["provider"] in PAUSED_PROVIDERS else 0
        paused = datetime.fromtimestamp(until, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if until else None
        out.append(r | classify(r, now) | {"role": ROLES.get(r["provider"]), "paused_until": paused})
    return out
