import time

import pytest
from fastapi.testclient import TestClient

from dashboard import server

web = TestClient(server.app)


@pytest.fixture
def online(monkeypatch):
    monkeypatch.setattr(server, "ONLINE", True)
    monkeypatch.setattr(server.session, "alert", "broken")
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "DEMO_PASSWORD"):
        monkeypatch.setenv(name, "secret")


def test_ai_needs_the_right_password_online(online):
    for body in ({"mode": "ai"}, {"mode": "ai", "password": "guess"}):
        assert web.post("/api/run", json=body).status_code == 403
        assert web.post("/api/score", json=body).status_code == 403


def test_ai_is_off_online_when_no_password_is_set(online, monkeypatch):
    monkeypatch.delenv("DEMO_PASSWORD")
    assert web.get("/api/state").json()["ai_ready"] is False
    assert web.post("/api/run", json={"mode": "ai", "password": ""}).status_code == 403


def test_secrets_are_never_sent_to_the_browser(online):
    assert "secret" not in web.get("/api/state").text
