"""Shared FastAPI dependencies: client IP, rate limiter, sessions, CSRF and
the job token."""

from __future__ import annotations

import re
import secrets
from datetime import date

from fastapi import Depends, Header, HTTPException, Request
from slowapi import Limiter

from app.config import settings
from app.services import auth

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def client_ip(request: Request) -> str:
    """The browser's IP. Requests normally arrive through the Next.js proxy, so
    the socket peer is the proxy; the proxy forwards the visitor's address in
    X-Forwarded-For. That header is trusted only when TRUST_PROXY_HEADERS is on
    and, if PROXY_SHARED_SECRET is set, the request carries the matching
    X-Proxy-Secret (so a client talking to the backend directly can't spoof it)."""
    peer = request.client.host if request.client else "unknown"
    if not settings.trust_proxy_headers:
        return peer
    if settings.proxy_shared_secret:
        sent = request.headers.get("x-proxy-secret", "")
        if not secrets.compare_digest(sent, settings.proxy_shared_secret):
            return peer
    fwd = request.headers.get("x-forwarded-for", "")
    first = fwd.split(",")[0].strip()
    return first[:64] if first else peer


limiter = Limiter(key_func=client_ip)


def optional_user(request: Request) -> dict | None:
    res = auth.session_user(request.cookies.get(auth.SESSION_COOKIE))
    if res is None:
        return None
    user, csrf = res
    request.state.csrf = csrf
    return user


def current_user(user: dict | None = Depends(optional_user)) -> dict:
    if user is None:
        raise HTTPException(401, "Sign in to use this feature.")
    return user


def csrf_protected(request: Request, user: dict = Depends(current_user),
                   x_csrf_token: str | None = Header(None)) -> dict:
    """State-changing requests from a signed-in user must echo the session's
    CSRF token, which only same-site JavaScript can read (via /auth/me)."""
    expected = getattr(request.state, "csrf", None)
    if not expected or not x_csrf_token or not secrets.compare_digest(x_csrf_token, expected):
        raise HTTPException(403, "Missing or invalid CSRF token. Reload the page and try again.")
    return user


def same_site_form(x_requested_with: str | None = Header(None)) -> None:
    """Login / signup / reset have no session yet. Requiring a custom header
    means a cross-site form or image can't submit them (browsers only send
    custom headers cross-origin after a CORS preflight, which we refuse)."""
    if x_requested_with != "CryptoSentinel":
        raise HTTPException(403, "Requests must come from the CryptoSentinel app.")


MIN_JOB_TOKEN_LENGTH = 32


def job_token_state() -> str:
    """'configured', 'missing' or 'too_short'. Anything but 'configured' means
    the HTTP job endpoints are closed (jobs still run from the CLI or the
    in-process scheduler, which never go through HTTP)."""
    if not settings.job_token:
        return "missing"
    return "configured" if len(settings.job_token) >= MIN_JOB_TOKEN_LENGTH else "too_short"


def require_job_token(x_job_token: str | None = Header(None)) -> None:
    """Fails closed: without a strong JOB_TOKEN on the server, every job
    request is refused. The header is compared in constant time and the
    token is never logged or echoed. Runs as a dependency, so a job is never
    started (or even queued) before this check passes. CORS is not
    authentication: this check applies to every caller, browser or not."""
    state = job_token_state()
    if state != "configured":
        raise HTTPException(503, "Job endpoints are disabled: JOB_TOKEN is not configured on the server"
                                 + (" (it must be at least 32 characters)" if state == "too_short" else "")
                                 + ". Run jobs with scripts/pipeline.py, or set JOB_TOKEN in backend/.env.")
    if not x_job_token:
        raise HTTPException(401, "Missing X-Job-Token header.")
    if not secrets.compare_digest(x_job_token.encode(), settings.job_token.encode()):
        raise HTTPException(403, "Invalid job token.")


def parse_date(value: str | None, name: str) -> str | None:
    if value is None or value == "":
        return None
    if not _DATE.match(value):
        raise HTTPException(422, f"{name} must be YYYY-MM-DD")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, f"{name} is not a valid date") from None
    return value
