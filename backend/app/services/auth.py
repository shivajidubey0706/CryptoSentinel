"""User accounts, password hashing and server-side sessions.

- Passwords: scrypt from Python's standard library (hashlib, backed by
  OpenSSL) with a random 16-byte salt and OWASP's recommended cost
  (N=2^17, r=8, p=1). Parameters are stored inside each hash so they can be
  raised later; older hashes are upgraded on the next successful login.
- Sessions: a random 256-bit token is sent as an HttpOnly, SameSite=Lax
  cookie; the database stores only its SHA-256 hash, so a leaked database
  does not contain usable session tokens. Each session also has a CSRF
  token that state-changing requests must echo in the X-CSRF-Token header.
- Login throttling: per-account lockout after repeated failures, in addition
  to per-IP rate limits on the routes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from app.config import settings
from app.db import get_account_conn, utc_now

log = logging.getLogger("cryptosentinel.auth")

SESSION_COOKIE = "cs_session"
MAX_FAILED = 5
LOCK_MINUTES = 15
RESET_MINUTES = 30
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
_R, _P = 8, 1


class AuthError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ── Passwords ──────────────────────────────────────────────────────────────

def _scrypt(password: str, salt: bytes, n: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=_R, p=_P, dklen=32, maxmem=256 * 1024 * 1024)


def hash_password(password: str, n: int | None = None) -> str:
    n = n or settings.scrypt_n
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, n)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${n}${_R}${_P}${b64(salt)}${b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt" or int(r) != _R or int(p) != _P:
            return False
        calc = _scrypt(password, base64.b64decode(salt), int(n))
        return hmac.compare_digest(calc, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


def needs_rehash(stored: str) -> bool:
    try:
        return int(stored.split("$")[1]) < settings.scrypt_n
    except (IndexError, ValueError):
        return True


_DUMMY_HASH: str | None = None


def _burn_time(password: str) -> None:
    """Hash against a dummy so 'unknown e-mail' and 'wrong password' take
    the same time and can't be told apart."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_urlsafe(12))
    verify_password(password, _DUMMY_HASH)


def validate_email(email: str) -> str:
    email = (email or "").strip().lower()
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise AuthError("Enter a valid e-mail address.", 422)
    return email


def validate_password(password: str, email: str = "") -> None:
    if len(password) < 10:
        raise AuthError("Password must be at least 10 characters.", 422)
    if len(password) > 128:
        raise AuthError("Password must be at most 128 characters.", 422)
    if len(set(password)) < 4:
        raise AuthError("Password is too repetitive.", 422)
    local = email.split("@")[0]
    if local and len(local) >= 4 and local in password.lower():
        raise AuthError("Password must not contain your e-mail name.", 422)


# ── Users ──────────────────────────────────────────────────────────────────

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def public_user(row) -> dict:
    return {"id": row["id"], "email": row["email"], "display_name": row["display_name"], "created_at": row["created_at"]}


def register(email: str, password: str, display_name: str | None) -> dict:
    email = validate_email(email)
    validate_password(password, email)
    name = (display_name or "").strip()[:60] or None
    with get_account_conn() as conn:
        row = conn.execute(
            "INSERT INTO users(email, password_hash, display_name, created_at) VALUES (?,?,?,?) "
            "ON CONFLICT(email) DO NOTHING RETURNING *",
            (email, hash_password(password), name, utc_now()),
        ).fetchone()
        if row is None:
            raise AuthError("An account with this e-mail already exists.", 409)
    return public_user(row)


def authenticate(email: str, password: str) -> dict:
    email = (email or "").strip().lower()
    with get_account_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if row is None:
        _burn_time(password)
        raise AuthError("Invalid e-mail or password.", 401)
    if row["locked_until"] and row["locked_until"] > utc_now():
        raise AuthError("Too many failed attempts. Try again in a few minutes.", 429)
    if not verify_password(password, row["password_hash"]):
        with get_account_conn() as conn:  # counted in the database, so parallel guesses cannot share one count
            failed = conn.execute("UPDATE users SET failed_logins=failed_logins+1 WHERE id=? RETURNING failed_logins", (row["id"],)).fetchone()
            if failed and failed["failed_logins"] >= MAX_FAILED:
                conn.execute("UPDATE users SET failed_logins=0, locked_until=? WHERE id=?",
                             (_iso(_now() + timedelta(minutes=LOCK_MINUTES)), row["id"]))
        raise AuthError("Invalid e-mail or password.", 401)
    with get_account_conn() as conn:
        new_hash = hash_password(password) if needs_rehash(row["password_hash"]) else row["password_hash"]
        conn.execute("UPDATE users SET failed_logins=0, locked_until=NULL, last_login_at=?, password_hash=? WHERE id=?",
                     (utc_now(), new_hash, row["id"]))
    return public_user(row)


# ── Sessions ───────────────────────────────────────────────────────────────

def create_session(user_id: int) -> tuple[str, str, datetime]:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    expires = _now() + timedelta(days=settings.session_days)
    with get_account_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (utc_now(),))
        conn.execute("INSERT INTO sessions(token_hash, user_id, csrf_token, created_at, expires_at, last_seen_at) VALUES (?,?,?,?,?,?)",
                     (_token_hash(token), user_id, csrf, utc_now(), _iso(expires), utc_now()))
    return token, csrf, expires


def session_user(token: str | None) -> tuple[dict, str] | None:
    """(user, csrf_token) for a valid session cookie, else None. Sliding
    expiry: a session used within its lifetime is extended."""
    if not token or len(token) > 200:
        return None
    th = _token_hash(token)
    with get_account_conn() as conn:
        row = conn.execute(
            """SELECT u.*, s.csrf_token, s.expires_at, s.last_seen_at FROM sessions s JOIN users u ON u.id = s.user_id
               WHERE s.token_hash=?""", (th,)).fetchone()
        if row is None:
            return None
        if row["expires_at"] <= utc_now():
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (th,))
            return None
        # touch at most hourly to avoid a write on every request
        if row["last_seen_at"] < _iso(_now() - timedelta(hours=1)):
            conn.execute("UPDATE sessions SET last_seen_at=?, expires_at=? WHERE token_hash=?",
                         (utc_now(), _iso(_now() + timedelta(days=settings.session_days)), th))
    return public_user(row), row["csrf_token"]


def end_session(token: str | None) -> None:
    if token:
        with get_account_conn() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))


def end_all_sessions(user_id: int) -> None:
    with get_account_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))


def change_password(user_id: int, current: str, new: str) -> None:
    with get_account_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not row or not verify_password(current, row["password_hash"]):
        raise AuthError("Current password is incorrect.", 403)
    validate_password(new, row["email"])
    with get_account_conn() as conn:
        conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(new), user_id))
    end_all_sessions(user_id)


def delete_account(user_id: int, password: str) -> None:
    with get_account_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        raise AuthError("Password is incorrect.", 403)
    with get_account_conn() as conn:
        conn.execute("DELETE FROM users WHERE id=?", (user_id,))


# ── Password reset ─────────────────────────────────────────────────────────

def email_configured() -> bool:
    return bool(settings.smtp_host and settings.smtp_from)


def _send_email(to: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.smtp_from, to, subject
    msg.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        smtp.starttls()
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(msg)


def request_reset(email: str) -> None:
    """Always behaves the same whether or not the account exists."""
    email = (email or "").strip().lower()
    with get_account_conn() as conn:
        row = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
    if row is None:
        return
    token = secrets.token_urlsafe(32)
    with get_account_conn() as conn:
        conn.execute("DELETE FROM password_resets WHERE user_id=? OR expires_at < ?", (row["id"], utc_now()))
        conn.execute("INSERT INTO password_resets(token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
                     (_token_hash(token), row["id"], utc_now(), _iso(_now() + timedelta(minutes=RESET_MINUTES))))
    link = f"{settings.public_site_url}/reset-password?token={token}"
    if email_configured():
        try:
            _send_email(email, "Reset your CryptoSentinel password",
                        f"Someone asked to reset the password for this account.\n\nOpen this link within {RESET_MINUTES} minutes:\n{link}\n\n"
                        "If it wasn't you, ignore this e-mail; your password stays the same.")
        except Exception as exc:  # noqa: BLE001
            log.error("password reset e-mail failed: %s", type(exc).__name__)
    elif settings.dev_log_reset_links:
        log.warning("DEV_LOG_RESET_LINKS is on; reset link for user %s: %s", row["id"], link)


def confirm_reset(token: str, new_password: str) -> None:
    th = _token_hash(token or "")
    with get_account_conn() as conn:
        row = conn.execute(
            "SELECT r.user_id, u.email FROM password_resets r JOIN users u ON u.id=r.user_id "
            "WHERE r.token_hash=? AND r.used_at IS NULL AND r.expires_at > ?", (th, utc_now())).fetchone()
    if row is None:
        raise AuthError("This reset link is invalid or has expired.", 400)
    validate_password(new_password, row["email"])
    new_hash = hash_password(new_password)
    with get_account_conn() as conn:
        # claimed first: of two requests with the same link only one can continue
        if conn.execute("UPDATE password_resets SET used_at=? WHERE token_hash=? AND used_at IS NULL", (utc_now(), th)).rowcount != 1:
            raise AuthError("This reset link is invalid or has expired.", 400)
        conn.execute("UPDATE users SET password_hash=?, failed_logins=0, locked_until=NULL WHERE id=?", (new_hash, row["user_id"]))
    end_all_sessions(row["user_id"])
