"""Shared HTTP client for the market-data providers.

- One pooled, thread-safe httpx.Client reused for every call (keep-alive,
  bounded connection pool) instead of a new client per request.
- Separate connect / read timeouts: an unreachable host fails within
  CONNECT_TIMEOUT seconds instead of waiting the full read timeout.
- Bounded retries with exponential back-off and full jitter for transient
  failures (network errors, timeouts, HTTP 5xx); HTTP 429 honours
  Retry-After up to `max_wait`; other 4xx are not retried.
- At most PER_HOST_CONCURRENCY requests in flight per provider host, and
  for hosts with a published per-minute limit a minimum gap between
  requests (MIN_INTERVAL), so bursts never trip the limit.
- Error messages are short, safe summaries (category + host), never URLs
  with keys, headers or response bodies.
- A small in-memory response cache so dashboard refreshes never hammer a
  free-tier API.
TLS certificate verification is always on.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any

import httpx

from app.config import settings

log = logging.getLogger("cryptosentinel.http")

USER_AGENT = "crypto-research-dashboard/2.0"
CONNECT_TIMEOUT = 5.0
PER_HOST_CONCURRENCY = 3
BACKOFF_CAP = 8.0

_cache: dict[str, tuple[float, Any]] = {}
_cache_lock = threading.Lock()
_client: httpx.Client | None = None
_client_lock = threading.Lock()
_host_slots: dict[str, threading.BoundedSemaphore] = {}
# Seconds between two requests to the same host. CoinGecko's keyless tier
# allows a few calls a minute from a shared IP; GDELT asks for one every 5 s.
MIN_INTERVAL = {"api.coingecko.com": 2.5, "api.gdeltproject.org": 5.5}
_host_next: dict[str, float] = {}
_spacing_lock = threading.Lock()


class ProviderError(RuntimeError):
    """Raised when an external provider cannot return usable data.
    `retry_after` is the wait in seconds the provider asked for, if it did."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


def client() -> httpx.Client:
    global _client
    with _client_lock:
        if _client is None or _client.is_closed:
            _client = httpx.Client(
                timeout=httpx.Timeout(settings.http_timeout, connect=min(CONNECT_TIMEOUT, settings.http_timeout)),
                limits=httpx.Limits(max_connections=12, max_keepalive_connections=6, keepalive_expiry=30),
                follow_redirects=True,
                verify=True,
            )
        return _client


def close() -> None:
    global _client
    with _client_lock:
        if _client is not None:
            _client.close()
            _client = None


def _slot(host: str) -> threading.BoundedSemaphore:
    with _client_lock:
        return _host_slots.setdefault(host, threading.BoundedSemaphore(PER_HOST_CONCURRENCY))


def _wait_turn(host: str) -> None:
    """Reserve the next request time for a spaced host, then sleep until it."""
    gap = MIN_INTERVAL.get(host)
    if not gap:
        return
    with _spacing_lock:
        now = time.monotonic()
        at = max(now, _host_next.get(host, 0.0))
        _host_next[host] = at + gap
    if at > now:
        time.sleep(at - now)


def describe(exc: Exception) -> str:
    """Safe one-line category for a transport error."""
    if isinstance(exc, httpx.ConnectTimeout):
        return "ConnectTimeout (no connection within the connect timeout)"
    if isinstance(exc, httpx.ConnectError):
        return "ConnectError (could not connect: DNS, network or TLS)"
    if isinstance(exc, httpx.ReadTimeout):
        return "ReadTimeout (connected but no response in time)"
    if isinstance(exc, httpx.RemoteProtocolError):
        return "RemoteProtocolError (connection closed by the provider)"
    if isinstance(exc, ValueError):
        return "invalid JSON in response"
    return type(exc).__name__


def backoff(attempt: int, cap: float) -> float:
    """Full-jitter exponential back-off: uniform(0, min(cap, 2**attempt))."""
    return random.uniform(0, min(cap, BACKOFF_CAP, 2.0 ** attempt))


def get(
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    ttl: float = 0,
    expect: str = "json",
    retries: int | None = None,
    max_wait: float = 60.0,
    timeout: float | None = None,
    connect_attempts: int = 1,
) -> Any:
    """GET with retries. `max_wait` caps any single back-off sleep; callers on
    a user request path pass a small value so a provider problem never ties
    up an API worker. `connect_attempts` repeats only the connection: such a
    request never reached the provider, so it costs nothing of its limit."""
    key = f"{url}?{sorted((params or {}).items())}|{expect}"
    if ttl:
        with _cache_lock:
            hit = _cache.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]

    host = httpx.URL(url).host
    attempts = (settings.http_retries if retries is None else retries) + 1
    merged_headers = {"User-Agent": USER_AGENT, "Accept": "application/json" if expect == "json" else "*/*"}
    merged_headers.update(headers or {})
    options = {} if timeout is None else {"timeout": httpx.Timeout(timeout, connect=CONNECT_TIMEOUT * 2)}
    last_error: Exception | None = None
    for attempt in range(attempts):
        final = attempt + 1 == attempts
        try:
            with _slot(host):
                for dial in range(1, connect_attempts + 1):
                    _wait_turn(host)
                    try:
                        resp = client().get(url, params=params, headers=merged_headers, **options)
                        break
                    except (httpx.ConnectTimeout, httpx.ConnectError):
                        if dial == connect_attempts:
                            raise
                        time.sleep(backoff(dial, max_wait))
            if resp.status_code == 429:
                try:
                    asked = float(resp.headers["Retry-After"])
                except (KeyError, ValueError):
                    asked = None
                last_error = ProviderError(f"rate limited by {host} (HTTP 429)", retry_after=asked)
                wait = asked if asked is not None else 2.0 ** (attempt + 1)
                if wait > max_wait or final:
                    raise last_error
                log.warning("429 from %s, waiting %.0fs", host, wait)
                time.sleep(wait)
                continue
            if resp.status_code >= 500:
                last_error = ProviderError(f"{host} returned HTTP {resp.status_code}")
                if not final:
                    time.sleep(backoff(attempt, max_wait))
                continue
            if resp.status_code >= 400:
                note = {451: " (unavailable for legal reasons: region blocked)", 403: " (forbidden)"}.get(resp.status_code, "")
                raise ProviderError(f"{host} returned HTTP {resp.status_code}{note}")
            data = resp.json() if expect == "json" else resp.text
            if ttl:
                with _cache_lock:
                    _cache[key] = (time.time(), data)
            return data
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            last_error = ProviderError(f"request to {host} failed: {describe(exc)}")
            if not final:
                time.sleep(backoff(attempt, max_wait))
    raise last_error or ProviderError(f"request to {host} failed")


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
