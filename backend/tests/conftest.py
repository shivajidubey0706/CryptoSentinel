import os
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture()
def temp_db(tmp_path):
    from app import db

    original = db.database_path()
    db.set_database_path(tmp_path / "test.db")
    db.init_db()
    yield tmp_path / "test.db"
    db.set_database_path(original)


def patch_settings(monkeypatch, **overrides):
    """Settings is a frozen dataclass imported by value into many modules;
    replace it everywhere for one test."""
    import dataclasses
    import sys as _sys

    import main  # noqa: F401 — load every module first, so none binds a patched object at import time
    from app import config

    old = config.settings
    new = dataclasses.replace(old, **overrides)
    for name, module in list(_sys.modules.items()):
        if (name.startswith("app.") or name == "main") and getattr(module, "settings", None) is old:
            monkeypatch.setattr(module, "settings", new)
    return new


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    """Tests never depend on the developer's backend/.env: no job token, no AI
    keys, no live .env reload, unless a test sets them explicitly."""
    patch_settings(monkeypatch, job_token="", anthropic_api_key="", openai_api_key="", ai_provider="", ai_model="",
                   ai_env_file=None, database_url="", scheduler_enabled=False, auto_catch_up=False, data_mode="sample")


@pytest.fixture()
def no_rate_limit():
    from app.deps import limiter

    limiter.enabled = False
    limiter.reset()
    yield
    limiter.enabled = True


@pytest.fixture()
def postgres(monkeypatch, isolated_settings):
    """An empty real PostgreSQL database for one test, used as DATABASE_URL.
    Needs TEST_DATABASE_URL (a server where databases may be created); CI sets it."""
    server = os.environ.get("TEST_DATABASE_URL")
    if not server:
        pytest.skip("TEST_DATABASE_URL is not set")
    import psycopg
    from psycopg.conninfo import make_conninfo

    from app import pg
    name = f"cs_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(server, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
    url = make_conninfo(server, dbname=name)
    patch_settings(monkeypatch, database_url=url)
    yield url
    pg.close()
    with psycopg.connect(server, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture(autouse=True)
def no_request_spacing(monkeypatch):
    """The per-host gap between provider requests is a production safeguard;
    tests that check it set it themselves."""
    from app.services import http

    monkeypatch.setattr(http, "MIN_INTERVAL", {})
    monkeypatch.setattr(http, "_host_next", {})
