"""Registration, login, sessions, password reset, watchlist and preferences."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.coins import COIN_REGISTRY
from app.config import settings
from app.db import get_account_conn, utc_now
from app.deps import csrf_protected, current_user, limiter, optional_user, same_site_form
from app.services import auth

router = APIRouter(prefix="/api/v1", tags=["account"])

DEFAULT_PREFS = {"default_coin": "BTC", "default_horizon": 1, "chart_range": "1Y", "theme": "system", "show_indicators": True}
MAX_WATCHLIST = 50


class RegisterBody(BaseModel):
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=128)
    display_name: str | None = Field(None, max_length=60)


class LoginBody(BaseModel):
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=128)


class ResetRequestBody(BaseModel):
    email: str = Field(..., max_length=254)


class ResetConfirmBody(BaseModel):
    token: str = Field(..., min_length=20, max_length=200)
    password: str = Field(..., max_length=128)


class PasswordChangeBody(BaseModel):
    current_password: str = Field(..., max_length=128)
    new_password: str = Field(..., max_length=128)


class DeleteBody(BaseModel):
    password: str = Field(..., max_length=128)


class PrefsBody(BaseModel):
    default_coin: str | None = Field(None, max_length=10)
    default_horizon: int | None = None
    chart_range: Literal["1M", "3M", "6M", "1Y", "3Y", "ALL"] | None = None
    theme: Literal["system", "light", "dark"] | None = None
    show_indicators: bool | None = None


def _set_session_cookie(response: Response, token: str, max_age: int) -> None:
    response.set_cookie(auth.SESSION_COOKIE, token, max_age=max_age, httponly=True, secure=settings.cookie_secure,
                        samesite="lax", path="/")


def _fail(exc: auth.AuthError):
    raise HTTPException(exc.status, str(exc)) from None


def _login_response(response: Response, user: dict) -> dict:
    token, csrf, _ = auth.create_session(user["id"])
    _set_session_cookie(response, token, settings.session_days * 86400)
    return {"user": user, "csrf_token": csrf}


@router.post("/auth/register", status_code=201, dependencies=[Depends(same_site_form)])
@limiter.limit("5/hour")
def register(request: Request, response: Response, body: RegisterBody):
    try:
        user = auth.register(body.email, body.password, body.display_name)
    except auth.AuthError as exc:
        _fail(exc)
    return _login_response(response, user)


@router.post("/auth/login", dependencies=[Depends(same_site_form)])
@limiter.limit("10/minute;60/hour")
def login(request: Request, response: Response, body: LoginBody):
    try:
        user = auth.authenticate(body.email, body.password)
    except auth.AuthError as exc:
        _fail(exc)
    return _login_response(response, user)


@router.post("/auth/logout")
def logout(request: Request, response: Response, _user: dict = Depends(csrf_protected)):
    auth.end_session(request.cookies.get(auth.SESSION_COOKIE))
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request, response: Response, user: dict | None = Depends(optional_user)):
    response.headers["Cache-Control"] = "no-store"
    if user is None:
        return {"user": None}
    return {"user": user, "csrf_token": request.state.csrf}


@router.post("/auth/password-reset/request", status_code=202, dependencies=[Depends(same_site_form)])
@limiter.limit("5/hour")
def reset_request(request: Request, body: ResetRequestBody, background: BackgroundTasks):
    # after the answer, so its timing does not reveal whether the account exists
    background.add_task(auth.request_reset, body.email)
    ready = auth.email_configured()
    return {"message": "If an account exists for that address, a reset link will be sent." if ready
            else "This site cannot send e-mail yet, so no reset link will be sent.",
            "email_delivery_configured": ready}


@router.post("/auth/password-reset/confirm", dependencies=[Depends(same_site_form)])
@limiter.limit("10/hour")
def reset_confirm(request: Request, body: ResetConfirmBody):
    try:
        auth.confirm_reset(body.token, body.password)
    except auth.AuthError as exc:
        _fail(exc)
    return {"message": "Password updated. Sign in with the new password."}


@router.post("/me/password")
@limiter.limit("10/hour")
def change_password(request: Request, response: Response, body: PasswordChangeBody, user: dict = Depends(csrf_protected)):
    try:
        auth.change_password(user["id"], body.current_password, body.new_password)
    except auth.AuthError as exc:
        _fail(exc)
    return _login_response(response, user)  # all old sessions were ended; issue a fresh one here


@router.post("/me/delete")
@limiter.limit("5/hour")
def delete_me(request: Request, response: Response, body: DeleteBody, user: dict = Depends(csrf_protected)):
    try:
        auth.delete_account(user["id"], body.password)
    except auth.AuthError as exc:
        _fail(exc)
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    return {"deleted": True}


# ── Watchlist ──────────────────────────────────────────────────────────────

def _watchlist(user_id: int) -> list[dict]:
    with get_account_conn() as conn:
        rows = conn.execute("SELECT symbol, added_at FROM watchlist WHERE user_id=? ORDER BY added_at", (user_id,)).fetchall()
    return [dict(r) for r in rows]


@router.get("/me/watchlist")
def get_watchlist(user: dict = Depends(current_user)):
    return {"items": _watchlist(user["id"])}


@router.put("/me/watchlist/{symbol}")
@limiter.limit("60/minute")
def add_watch(request: Request, symbol: str, user: dict = Depends(csrf_protected)):
    s = symbol.upper().strip()
    if s not in COIN_REGISTRY:
        raise HTTPException(404, f"Unknown coin '{symbol[:20]}'")
    with get_account_conn() as conn:
        n = conn.execute("SELECT COUNT(*) AS n FROM watchlist WHERE user_id=?", (user["id"],)).fetchone()["n"]
        if n >= MAX_WATCHLIST:
            raise HTTPException(409, f"A watchlist can hold at most {MAX_WATCHLIST} coins.")
        conn.execute("INSERT INTO watchlist(user_id, symbol, added_at) VALUES (?,?,?) ON CONFLICT DO NOTHING", (user["id"], s, utc_now()))
    return {"items": _watchlist(user["id"])}


@router.delete("/me/watchlist/{symbol}")
@limiter.limit("60/minute")
def remove_watch(request: Request, symbol: str, user: dict = Depends(csrf_protected)):
    with get_account_conn() as conn:
        conn.execute("DELETE FROM watchlist WHERE user_id=? AND symbol=?", (user["id"], symbol.upper().strip()))
    return {"items": _watchlist(user["id"])}


# ── Preferences ────────────────────────────────────────────────────────────

def _prefs(user_id: int) -> dict:
    with get_account_conn() as conn:
        row = conn.execute("SELECT prefs_json FROM user_preferences WHERE user_id=?", (user_id,)).fetchone()
    return DEFAULT_PREFS | (json.loads(row["prefs_json"]) if row else {})


@router.get("/me/preferences")
def get_prefs(user: dict = Depends(current_user)):
    return {"preferences": _prefs(user["id"]), "options": {"coins": list(settings.coins), "horizons": list(settings.pm_horizons)}}


@router.put("/me/preferences")
@limiter.limit("30/minute")
def put_prefs(request: Request, body: PrefsBody, user: dict = Depends(csrf_protected)):
    update = body.model_dump(exclude_none=True)
    if "default_coin" in update:
        update["default_coin"] = update["default_coin"].upper()
        if update["default_coin"] not in settings.coins:
            raise HTTPException(422, "default_coin is not a supported coin")
    if "default_horizon" in update and update["default_horizon"] not in settings.pm_horizons:
        raise HTTPException(422, f"default_horizon must be one of {list(settings.pm_horizons)}")
    prefs = _prefs(user["id"]) | update
    with get_account_conn() as conn:
        conn.execute("""INSERT INTO user_preferences(user_id, prefs_json, updated_at) VALUES (?,?,?)
                        ON CONFLICT(user_id) DO UPDATE SET prefs_json=excluded.prefs_json, updated_at=excluded.updated_at""",
                     (user["id"], json.dumps(prefs), utc_now()))
    return {"preferences": prefs}
