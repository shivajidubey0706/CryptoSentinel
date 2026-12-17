import sys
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
                   ai_env_file=None, scheduler_enabled=False, auto_catch_up=False, data_mode="sample")


@pytest.fixture()
def no_rate_limit():
    from app.deps import limiter

    limiter.enabled = False
    limiter.reset()
    yield
    limiter.enabled = True
