"""FastAPI smoke tests with the ADK runner stubbed out.

We don't want tests to spin up the real ADK Agent / hit OpenRouter / hit the
MCP server, so we monkey-patch ``agent.app._create_runner`` to return a
trivial fake before the lifespan runs.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


class _FakeRunner:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def chat(self, *, user_id: str, session_id: str, message: str) -> str:
        self.calls.append({"user_id": user_id, "session_id": session_id, "message": message})
        return f"pong: {message}"

    async def aclose(self) -> None:
        return None


@pytest.fixture
def fake_runner(monkeypatch: pytest.MonkeyPatch) -> _FakeRunner:
    fake = _FakeRunner()

    async def _factory():
        return fake

    monkeypatch.setattr("agent.app._create_runner", _factory)
    return fake


@pytest.fixture
def client(fake_runner: _FakeRunner) -> TestClient:
    # Import here so the monkeypatch is applied before the lifespan runs.
    from agent.app import app

    with TestClient(app) as c:
        yield c


def test_health(client: TestClient):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["provider"] in ("openrouter", "gemini")
    assert body["model"]
    assert body["mcp_url"]


def test_chat_roundtrip(client: TestClient, fake_runner: _FakeRunner):
    r = client.post(
        "/chat",
        json={"session_id": "wa-1", "message": "ping", "sender_name": "Tester"},
    )
    assert r.status_code == 200
    assert r.json() == {"reply": "pong: ping"}

    # Bridge contract: WhatsApp chat id is reused as both user_id and session_id.
    assert fake_runner.calls == [
        {"user_id": "wa-1", "session_id": "wa-1", "message": "ping"}
    ]


def test_chat_rejects_empty_message(client: TestClient):
    r = client.post("/chat", json={"session_id": "x", "message": ""})
    assert r.status_code == 422


def test_chat_falls_back_on_runner_exception(client: TestClient, fake_runner: _FakeRunner):
    async def boom(**kwargs):
        raise RuntimeError("mcp went away")

    fake_runner.chat = boom  # type: ignore[assignment]

    r = client.post("/chat", json={"session_id": "x", "message": "hi"})
    assert r.status_code == 200
    assert r.json()["reply"].startswith("Sorry")
