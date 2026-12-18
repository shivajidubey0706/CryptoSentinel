"""The port must open before slow start-up work: hosts stop a service whose port stays closed."""

import threading
import time

from fastapi.testclient import TestClient

import main
from tests.conftest import patch_settings


def _wait(condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        time.sleep(0.02)
    assert condition()


def _slow_restore(monkeypatch, error=None):
    release, order = threading.Event(), []

    def restore():
        assert release.wait(20)
        order.append("restored")
        if error:
            raise error
    patch_settings(monkeypatch, auto_catch_up=True, scheduler_enabled=True)
    monkeypatch.setattr(main.seed, "restore", restore)
    monkeypatch.setattr(main.scheduler, "catch_up_in_background", lambda: order.append("catch_up"))
    monkeypatch.setattr(main.scheduler, "start_background", lambda: order.append("scheduler"))
    return release, order


def test_server_answers_while_the_bundle_is_still_loading(temp_db, monkeypatch):
    release, order = _slow_restore(monkeypatch)
    with TestClient(main.app) as c:  # entering means start-up finished and the port would be open
        health = c.get("/health")
        assert health.status_code == 200 and health.json()["data_ready"] is False
        waiting = c.get("/api/v1/assets")
        assert waiting.status_code == 503 and "loading" in waiting.json()["detail"] and waiting.headers["retry-after"]
        assert order == []  # no job runs on half-loaded data
        release.set()
        _wait(lambda: order == ["restored", "catch_up", "scheduler"])
        assert c.get("/health").json()["data_ready"] is True
        assert c.get("/api/v1/assets").status_code == 200


def test_failed_restore_does_not_block_the_api(temp_db, monkeypatch):
    release, order = _slow_restore(monkeypatch, error=RuntimeError("broken bundle"))
    release.set()
    with TestClient(main.app) as c:
        _wait(lambda: order == ["restored", "catch_up", "scheduler"])
        assert c.get("/api/v1/assets").status_code == 200
