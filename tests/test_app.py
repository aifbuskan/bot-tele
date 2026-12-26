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


def test_webhook_schedules_update_without_waiting_for_processing(monkeypatch, caplog):
    fake_application = SimpleNamespace(bot=object())
    fake_update = SimpleNamespace(
        update_id=123,
        effective_user=SimpleNamespace(id=42),
    )
    processor = SimpleNamespace(pending_count=1, submit=Mock())

    monkeypatch.setattr(app, "BOT_TOKEN", "secret")
    monkeypatch.setattr(app, "get_telegram_application", lambda: fake_application)
    monkeypatch.setattr(app, "get_telegram_processor", lambda application: processor)
    monkeypatch.setattr(app.Update, "de_json", lambda payload, bot: fake_update)

    with caplog.at_level("INFO", logger="latency"):
        response = app.app.test_client().post(
            "/webhook/secret",
            json={"update_id": 123},
        )

    assert response.status_code == 200
    processor.submit.assert_called_once()
    scheduled_update, completion_callback, command_name = processor.submit.call_args.args
    assert scheduled_update is fake_update
    assert command_name is None
    completion_callback(None)
    assert "event=webhook_received" in caplog.text
    assert "event=update_parsed" in caplog.text
    assert "event=webhook_accepted" in caplog.text


def test_webhook_timing_logs_never_include_message_content(monkeypatch, caplog):
    private_text = "private task and secret prompt"
    fake_application = SimpleNamespace(bot=object())
    fake_update = SimpleNamespace(
        update_id=321,
        effective_user=SimpleNamespace(id=42),
        effective_message=SimpleNamespace(text=f"/ask {private_text}"),
    )
    processor = SimpleNamespace(pending_count=1, submit=Mock())
    monkeypatch.setattr(app, "BOT_TOKEN", "secret")
    monkeypatch.setattr(app, "get_telegram_application", lambda: fake_application)
    monkeypatch.setattr(app, "get_telegram_processor", lambda application: processor)
    monkeypatch.setattr(app.Update, "de_json", lambda payload, bot: fake_update)

    with caplog.at_level("INFO", logger="latency"):
        response = app.app.test_client().post(
            "/webhook/secret",
            json={"update_id": 321, "message": {"text": private_text}},
        )

    assert response.status_code == 200
    assert private_text not in caplog.text
    assert "secret" not in caplog.text


def test_webhook_duplicate_update_is_acked_without_rescheduling(monkeypatch):
    fake_application = SimpleNamespace(bot=object())
    fake_update = SimpleNamespace(
        update_id=124,
        effective_user=SimpleNamespace(id=42),
    )
    processor = SimpleNamespace(pending_count=1, submit=Mock())

    monkeypatch.setattr(app, "BOT_TOKEN", "secret")
    monkeypatch.setattr(app, "get_telegram_application", lambda: fake_application)
    monkeypatch.setattr(app, "get_telegram_processor", lambda application: processor)
    monkeypatch.setattr(app.Update, "de_json", lambda payload, bot: fake_update)
    app.update_deduplicator.mark_seen(124)

    response = app.app.test_client().post("/webhook/secret", json={"update_id": 124})

    assert response.status_code == 200
    processor.submit.assert_not_called()
    app.update_deduplicator.forget(124)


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

    assert {"edit", "stats", "story", "note", "pending", "recap"} <= commands
    assert built_application.update_processor.max_concurrent_updates == 5
