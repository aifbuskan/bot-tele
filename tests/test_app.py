"""Tests for the Flask webhook response contract."""

from types import SimpleNamespace
from unittest.mock import Mock

import app


def test_healthz_returns_ok(monkeypatch):
    response = app.app.test_client().get("/healthz")

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "ok"


def test_webhook_rejects_wrong_token(monkeypatch):
    monkeypatch.setattr(app, "BOT_TOKEN", "secret")

    response = app.app.test_client().post("/webhook/wrong")

    assert response.status_code == 403


def test_webhook_starts_worker_and_returns_immediately(monkeypatch):
    fake_application = SimpleNamespace(bot=object())
    fake_update = SimpleNamespace(
        update_id=123,
        effective_user=SimpleNamespace(id=42),
    )
    thread_start = Mock()

    monkeypatch.setattr(app, "BOT_TOKEN", "secret")
    monkeypatch.setattr(app, "get_telegram_application", lambda: fake_application)
    monkeypatch.setattr(app.Update, "de_json", lambda payload, bot: fake_update)
    monkeypatch.setattr(app.threading.Thread, "start", thread_start)

    response = app.app.test_client().post(
        "/webhook/secret",
        json={"update_id": 123},
    )

    assert response.status_code == 200
    thread_start.assert_called_once()
