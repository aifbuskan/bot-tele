"""Tests for the Flask webhook response contract."""

from types import SimpleNamespace
from unittest.mock import Mock

from telegram.ext import CommandHandler

import app
from telegram_handlers import application as telegram_application


def test_healthz_returns_ok(monkeypatch):
    response = app.app.test_client().get("/healthz")

    assert response.status_code == 200
    assert response.get_data(as_text=True) == "ok"


def test_dashboard_serves_index_and_built_assets(tmp_path, monkeypatch):
    assets = tmp_path / "assets"
    assets.mkdir()
    (tmp_path / "index.html").write_text("<main>dashboard</main>", encoding="utf-8")
    (assets / "app.js").write_text("console.log('dashboard')", encoding="utf-8")
    monkeypatch.setattr(app, "FRONTEND_DIST", tmp_path)

    page = app.app.test_client().get("/")
    asset = app.app.test_client().get("/assets/app.js")

    assert page.status_code == 200
    assert "dashboard" in page.get_data(as_text=True)
    assert asset.status_code == 200
    assert "console.log" in asset.get_data(as_text=True)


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


def test_new_commands_are_registered(monkeypatch):
    monkeypatch.setattr(
        telegram_application,
        "BOT_TOKEN",
        "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi",
    )

    built_application = telegram_application.build_application()
    commands = {
        next(iter(handler.commands))
        for handlers in built_application.handlers.values()
        for handler in handlers
        if isinstance(handler, CommandHandler)
    }

    assert {"edit", "stats", "note", "pending"} <= commands
