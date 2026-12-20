"""Accounts, sessions, CSRF, lockout, ownership of user data, and the
client-IP logic used for rate limits."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import patch_settings

H = {"X-Requested-With": "CryptoSentinel"}
PW = "correct horse battery"


@pytest.fixture(params=["sqlite", "postgres"])
def client(request, temp_db, monkeypatch, no_rate_limit):
    """Every account test runs on both databases."""
    if request.param == "postgres":
        request.getfixturevalue("postgres")
    patch_settings(monkeypatch, scrypt_n=2**12)  # fast hashing in tests only
    import main

    with TestClient(main.app) as c:
        yield c


def register(c, email="alice@example.com", pw=PW):
    r = c.post("/api/v1/auth/register", json={"email": email, "password": pw}, headers=H)
    assert r.status_code == 201, r.text
    return r.json()["csrf_token"]


def test_password_hash_format_and_verify(monkeypatch):
    from app.services import auth
    patch_settings(monkeypatch, scrypt_n=2**12)
    h = auth.hash_password("s3cret-password")
    assert h.startswith("scrypt$4096$8$1$") and "s3cret" not in h
    assert auth.verify_password("s3cret-password", h) and not auth.verify_password("wrong", h)
    assert auth.hash_password("s3cret-password") != h  # random salt


def test_register_sets_httponly_cookie_and_me_works(client):
    r = client.post("/api/v1/auth/register", json={"email": "Bob@Example.com", "password": PW, "display_name": "Bob"}, headers=H)
    assert r.status_code == 201
    cookie = r.headers["set-cookie"]
    assert "cs_session=" in cookie and "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["email"] == "bob@example.com" and me["csrf_token"]
    assert "password" not in str(me)


def test_register_validation_and_duplicates(client):
    assert client.post("/api/v1/auth/register", json={"email": "x@example.com", "password": "short"}, headers=H).status_code == 422
    assert client.post("/api/v1/auth/register", json={"email": "not-an-email", "password": PW}, headers=H).status_code == 422
    register(client, "dup@example.com")
    client.cookies.clear()
    assert client.post("/api/v1/auth/register", json={"email": "DUP@example.com", "password": PW}, headers=H).status_code == 409


def test_auth_forms_need_app_header(client):
    assert client.post("/api/v1/auth/register", json={"email": "a@example.com", "password": PW}).status_code == 403


def test_login_logout_and_generic_errors(client):
    register(client)
    client.cookies.clear()
    bad = client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "wrong password!"}, headers=H)
    unknown = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": PW}, headers=H)
    assert bad.status_code == unknown.status_code == 401 and bad.json() == unknown.json()
    ok = client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": PW}, headers=H)
    assert ok.status_code == 200
    csrf = ok.json()["csrf_token"]
    assert client.post("/api/v1/auth/logout").status_code == 403  # CSRF token required
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    assert client.get("/api/v1/auth/me").json()["user"] is None


def test_lockout_after_repeated_failures(client):
    register(client)
    client.cookies.clear()
    for _ in range(5):
        client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "wrong password!"}, headers=H)
    r = client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": PW}, headers=H)
    assert r.status_code == 429


def test_watchlist_requires_auth_csrf_and_is_per_user(client):
    assert client.get("/api/v1/me/watchlist").status_code == 401
    csrf_a = register(client, "a@example.com")
    assert client.put("/api/v1/me/watchlist/BTC").status_code == 403
    r = client.put("/api/v1/me/watchlist/btc", headers={"X-CSRF-Token": csrf_a})
    assert r.status_code == 200 and [i["symbol"] for i in r.json()["items"]] == ["BTC"]
    assert client.put("/api/v1/me/watchlist/NOPE", headers={"X-CSRF-Token": csrf_a}).status_code == 404
    client.put("/api/v1/me/watchlist/ETH", headers={"X-CSRF-Token": csrf_a})

    client.cookies.clear()
    csrf_b = register(client, "b@example.com")
    assert client.get("/api/v1/me/watchlist").json()["items"] == []        # B can't see A's list
    assert client.put("/api/v1/me/watchlist/ETH", headers={"X-CSRF-Token": csrf_a}).status_code == 403  # A's token is useless to B

    client.cookies.clear()
    client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": PW}, headers=H)
    assert [i["symbol"] for i in client.get("/api/v1/me/watchlist").json()["items"]] == ["BTC", "ETH"]  # persisted
    assert csrf_b


def test_preferences_validated_and_saved(client):
    csrf = register(client)
    h = {"X-CSRF-Token": csrf}
    assert client.put("/api/v1/me/preferences", json={"default_coin": "XYZ"}, headers=h).status_code == 422
    assert client.put("/api/v1/me/preferences", json={"chart_range": "10Y"}, headers=h).status_code == 422
    r = client.put("/api/v1/me/preferences", json={"default_coin": "eth", "theme": "dark"}, headers=h)
    assert r.status_code == 200 and r.json()["preferences"]["default_coin"] == "ETH"
    assert client.get("/api/v1/me/preferences").json()["preferences"]["theme"] == "dark"


def test_password_reset_flow(client, monkeypatch):
    from app.services import auth
    register(client)
    client.cookies.clear()
    captured = {}
    monkeypatch.setattr(auth, "email_configured", lambda: True)
    monkeypatch.setattr(auth, "_send_email", lambda to, subject, body: captured.update(body=body))
    r1 = client.post("/api/v1/auth/password-reset/request", json={"email": "alice@example.com"}, headers=H)
    r2 = client.post("/api/v1/auth/password-reset/request", json={"email": "ghost@example.com"}, headers=H)
    assert r1.status_code == r2.status_code == 202 and r1.json()["message"] == r2.json()["message"]
    token = captured["body"].split("token=")[1].split()[0]
    new = "a brand new passphrase"
    assert client.post("/api/v1/auth/password-reset/confirm", json={"token": token, "password": new}, headers=H).status_code == 200
    assert client.post("/api/v1/auth/password-reset/confirm", json={"token": token, "password": new}, headers=H).status_code == 400  # single use
    assert client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": new}, headers=H).status_code == 200


def test_delete_account(client):
    csrf = register(client)
    assert client.post("/api/v1/me/delete", json={"password": "nope nope nope"}, headers={"X-CSRF-Token": csrf}).status_code == 403
    assert client.post("/api/v1/me/delete", json={"password": PW}, headers={"X-CSRF-Token": csrf}).status_code == 200
    assert client.get("/api/v1/auth/me").json()["user"] is None


def test_client_ip_behind_proxy(monkeypatch):
    from starlette.requests import Request

    from app import deps

    def req(headers):
        scope = {"type": "http", "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()], "client": ("127.0.0.1", 1)}
        return Request(scope)

    patch_settings(monkeypatch, trust_proxy_headers=True, proxy_shared_secret="")
    assert deps.client_ip(req({"X-Forwarded-For": "203.0.113.5, 10.0.0.1"})) == "203.0.113.5"
    patch_settings(monkeypatch, trust_proxy_headers=True, proxy_shared_secret="s3")
    assert deps.client_ip(req({"X-Forwarded-For": "203.0.113.5"})) == "127.0.0.1"   # no secret → ignored
    assert deps.client_ip(req({"X-Forwarded-For": "203.0.113.5", "X-Proxy-Secret": "s3"})) == "203.0.113.5"
    patch_settings(monkeypatch, trust_proxy_headers=False)
    assert deps.client_ip(req({"X-Forwarded-For": "203.0.113.5"})) == "127.0.0.1"


def test_job_endpoints_require_token_when_configured(client, monkeypatch):
    patch_settings(monkeypatch, job_token="t" * 40, scrypt_n=2**12)
    assert client.post("/api/v1/jobs/market-refresh").status_code == 401
    assert client.post("/api/v1/jobs/train-price-models", headers={"X-Job-Token": "bad"}).status_code == 403
    assert client.post("/api/v1/jobs/train").status_code == 401   # research job uses the same token


def test_parallel_wrong_passwords_are_all_counted(client):
    """Two requests that read the account at the same moment must not share one count."""
    from app.db import get_account_conn
    from app.services import auth

    register(client)
    real = auth.verify_password

    def slow_check(password, stored):  # another wrong guess is counted while this one is being checked
        with get_account_conn() as conn:
            conn.execute("UPDATE users SET failed_logins=failed_logins+1")
        return real(password, stored)

    auth.verify_password = slow_check
    try:
        for _ in range(3):
            with pytest.raises(auth.AuthError):
                auth.authenticate("alice@example.com", "wrong password!")
    finally:
        auth.verify_password = real
    with pytest.raises(auth.AuthError, match="Too many"):
        auth.authenticate("alice@example.com", PW)


def test_reset_request_never_claims_an_email_was_sent_without_smtp(client):
    r = client.post("/api/v1/auth/password-reset/request", json={"email": "ghost@example.com"}, headers=H).json()
    assert r["email_delivery_configured"] is False and "cannot send" in r["message"]
