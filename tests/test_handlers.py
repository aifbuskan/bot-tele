"""Unit test handler command through the application service boundary."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from telegram_handlers.commands import CommandHandlers


class FakeTaskService:
    def __init__(self):
        self.active = []
        self.year = []
        self.month = []

    def list_active(self, user_id):
        return self.active

    def list_archive_year(self, user_id, year):
        self.year_call = (user_id, year)
        return self.year

    def list_archive_month(self, user_id, month):
        self.month_call = (user_id, month)
        return self.month


def test_list_includes_tasks_from_different_months(monkeypatch):
    service = FakeTaskService()
    service.active = [
        {"id": 1, "created_at": "2025-11-30 10:00:00", "status": "done", "task_text": "Task lama"},
        {
            "id": 2,
            "created_at": "2026-12-01 10:00:00",
            "status": "pending",
            "task_text": "Task baru",
        },
    ]
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_list(update, SimpleNamespace()))

    message = update.message.reply_text.await_args.args[0]
    assert "Semua task aktif" in message
    assert "Task lama" in message
    assert "Task baru" in message
    assert "[30-11-2025]" in message
    assert "[01-12-2026]" in message


def test_archive_defaults_to_current_year(monkeypatch):
    service = FakeTaskService()
    handlers = CommandHandlers(service)
    monkeypatch.setattr(
        "telegram_handlers.commands.time.localtime", lambda: SimpleNamespace(tm_year=2026)
    )
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_archive(update, SimpleNamespace(args=[])))

    assert service.year_call == (42, 2026)
    update.message.reply_text.assert_awaited_once_with("Tidak ada arsip untuk 2026.")


def test_archive_accepts_month_name_and_custom_year(monkeypatch):
    service = FakeTaskService()
    handlers = CommandHandlers(service)
    monkeypatch.setattr(
        "telegram_handlers.commands.time.localtime", lambda: SimpleNamespace(tm_year=2026)
    )
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_archive(update, SimpleNamespace(args=["2025", "Okt"])))

    assert service.month_call == (42, "2025-10")
    update.message.reply_text.assert_awaited_once_with("Tidak ada arsip untuk Okt 2025.")
