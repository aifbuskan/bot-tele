"""Unit test handler command through the application service boundary."""

import asyncio
from datetime import datetime as DateTime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from telegram_handlers.commands import CommandHandlers


class FakeTaskService:
    def __init__(self):
        self.active = []
        self.year = []
        self.month = []
        self.all_archive = []
        self.pending = []

    def list_pending(self, user_id):
        self.pending_call = user_id
        return self.pending

    def list_active(self, user_id):
        return self.active

    def list_archive_year(self, user_id, year):
        self.year_call = (user_id, year)
        return self.year

    def list_archive_month(self, user_id, month):
        self.month_call = (user_id, month)
        return self.month

    def list_all_archive(self, user_id):
        self.all_archive_call = user_id
        return self.all_archive


def test_list_includes_tasks_from_different_months(monkeypatch):
    service = FakeTaskService()
    service.active = [
        {
            "id": 1,
            "created_at": "2025-11-30 10:00:00",
            "status": "done",
            "task_text": "Task lama",
            "due_date": "2025-12-05",
        },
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
    assert "<b>TASK AKTIF</b>" in message
    assert "Task lama" in message
    assert "Tenggat 05-12-2025" in message
    assert "Task baru" in message
    assert "Dibuat 30-11-2025" in message
    assert "Dibuat 01-12-2026" in message


def test_pending_lists_only_pending_tasks():
    service = FakeTaskService()
    service.pending = [
        {
            "id": 7,
            "created_at": "2026-12-17 10:00:00",
            "status": "pending",
            "task_text": "Belajar <Python>",
            "due_date": "2026-12-20",
        }
    ]
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_pending(update, SimpleNamespace()))

    assert service.pending_call == 42
    message = update.message.reply_text.await_args.args[0]
    assert "<b>TASK PENDING</b>" in message
    assert "Belajar &lt;Python&gt;" in message
    assert "Tenggat 20-12-2026" in message


def test_pending_reports_empty_list():
    handlers = CommandHandlers(FakeTaskService())
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_pending(update, SimpleNamespace()))

    update.message.reply_text.assert_awaited_once_with(
        "Tidak ada task pending. Semua task sudah selesai!"
    )


def test_archive_without_args_groups_all_years_and_months():
    service = FakeTaskService()
    service.all_archive = [
        {
            "original_id": 1,
            "created_at": "2027-01-03 10:00:00",
            "status": "pending",
            "task_text": "Aktif baru",
        },
        {
            "original_id": 2,
            "created_at": "2026-12-30 10:00:00",
            "status": "done",
            "task_text": "Task <selesai>",
            "due_date": "2027-01-05",
        },
        {
            "original_id": 3,
            "created_at": "2026-02-01 10:00:00",
            "status": "pending",
            "task_text": "Task lama",
        },
    ]
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_archive(update, SimpleNamespace(args=[])))

    assert service.all_archive_call == 42
    message = update.message.reply_text.await_args.args[0]
    assert message.index("2027") < message.index("2026")
    assert message.index("Desember") < message.index("Februari")
    assert "━━━━━━━━━━━━━━━━" in message
    assert "──── Desember ────" in message
    assert "Task &lt;selesai&gt;" in message
    assert "Tenggat 05-01-2027" in message
    update.message.reply_text.assert_awaited_once()


def test_archive_without_args_reports_empty_archive():
    service = FakeTaskService()
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_archive(update, SimpleNamespace(args=[])))

    update.message.reply_text.assert_awaited_once_with("Belum ada arsip yang tersimpan.")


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


def test_delete_logs_missing_task_without_task_content(caplog):
    service = FakeTaskService()
    service.delete = lambda user_id, task_id: False
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    with caplog.at_level("WARNING", logger="telegram_handlers.commands"):
        asyncio.run(handlers.cmd_delete(update, SimpleNamespace(args=["17"])))

    assert "task_delete_missed user_id=42 task_id=17" in caplog.text
    assert (
        "Task tidak ditemukan atau bukan milik kamu."
        in update.message.reply_text.await_args.args[0]
    )


def test_edit_updates_task_text_for_user():
    service = FakeTaskService()
    service.edit = Mock(return_value=True)
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_edit(update, SimpleNamespace(args=["7", "Tugas", "baru"])))

    service.edit.assert_called_once_with(42, 7, "Tugas baru")
    update.message.reply_text.assert_awaited_once_with(
        "✏️ Task <b>#7</b> berhasil diperbarui.", parse_mode="HTML"
    )


def test_edit_reports_task_not_owned():
    service = FakeTaskService()
    service.edit = Mock(return_value=False)
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_edit(update, SimpleNamespace(args=["7", "Tugas", "baru"])))

    update.message.reply_text.assert_awaited_once_with(
        "Task tidak ditemukan atau bukan milik kamu."
    )


def test_stats_reports_active_and_archived_counts():
    service = FakeTaskService()
    service.stats = Mock(
        return_value={
            "active_pending": 2,
            "active_done": 3,
            "archive_pending": 4,
            "archive_done": 5,
        }
    )
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_stats(update, SimpleNamespace()))

    message = update.message.reply_text.await_args.args[0]
    assert "<b>AKTIF</b>" in message
    assert "Jumlah      <b>5</b>" in message
    assert "<b>ARSIP</b>" in message
    assert "Jumlah      <b>9</b>" in message
    assert "Progres selesai: <b>57%</b>" in message
    assert "8/14 task" in message


def test_note_saves_entry_with_configured_local_date(monkeypatch):
    class FrozenDateTime:
        @staticmethod
        def now(tz=None):
            return DateTime(2026, 12, 3, 10, 0, tzinfo=tz)

    monkeypatch.setattr("telegram_handlers.commands.datetime", FrozenDateTime)
    service = FakeTaskService()
    service.add_daily_note = Mock(return_value=15)
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_note(update, SimpleNamespace(args=["Hari", "yang", "baik"])))

    service.add_daily_note.assert_called_once_with(42, "2026-12-03", "Hari yang baik")
    update.message.reply_text.assert_awaited_once_with(
        "✨ <b>CATATAN TERSIMPAN</b>\n━━━━━━━━━━━━━━━━\n🗓 03-12-2026  ·  ID <b>#15</b>",
        parse_mode="HTML",
    )


def test_note_shows_entries_for_requested_date():
    service = FakeTaskService()
    service.list_daily_notes = Mock(
        return_value=[
            {"id": 8, "note_text": "Catatan kedua"},
            {"id": 7, "note_text": "Catatan pertama"},
        ]
    )
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_note(update, SimpleNamespace(args=["2026-12-02"])))

    service.list_daily_notes.assert_called_once_with(42, "2026-12-02")
    message = update.message.reply_text.await_args.args[0]
    assert "CATATAN HARIAN · 02-12-2026" in message
    assert "<b>#7</b> · Catatan pertama" in message
    assert "<b>#8</b> · Catatan kedua" in message
    assert message.index("Catatan pertama") < message.index("Catatan kedua")


def test_note_edit_uses_note_id_and_new_text():
    service = FakeTaskService()
    service.edit_daily_note = Mock(return_value=True)
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_note(update, SimpleNamespace(args=["edit", "19", "Teks", "baru"])))

    service.edit_daily_note.assert_called_once_with(42, 19, "Teks baru")
    update.message.reply_text.assert_awaited_once_with(
        "✏️ Catatan <b>#19</b> diperbarui.", parse_mode="HTML"
    )


def test_note_delete_rejects_note_owned_by_another_user():
    service = FakeTaskService()
    service.delete_daily_note = Mock(return_value=False)
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_note(update, SimpleNamespace(args=["delete", "19"])))

    service.delete_daily_note.assert_called_once_with(42, 19)
    update.message.reply_text.assert_awaited_once_with(
        "Catatan tidak ditemukan atau bukan milik kamu."
    )


def test_add_duplicate_update_does_not_confirm_or_add_again():
    service = FakeTaskService()
    service.add_many_once = Mock(return_value=None)
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        update_id=987654,
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_add(update, SimpleNamespace(args=["task1,", "task2,", "task3"])))

    service.add_many_once.assert_called_once_with(
        42, ["task1", "task2", "task3"], 987654, due_date=None
    )
    update.message.reply_text.assert_not_awaited()


def test_add_splits_comma_separated_tasks_and_reports_ids():
    service = FakeTaskService()
    service.add_many_once = Mock(return_value=[11, 12, 13])
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        update_id=987655,
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(
        handlers.cmd_add(
            update,
            SimpleNamespace(args=["task1 ,", "task2,", "task3"]),
        )
    )

    service.add_many_once.assert_called_once_with(
        42, ["task1", "task2", "task3"], 987655, due_date=None
    )
    update.message.reply_text.assert_awaited_once_with(
        "✨ <b>TASK DITAMBAHKAN</b>\n"
        "━━━━━━━━━━━━━━━━\n"
        "📌 Jumlah: <b>3</b>\n"
        "🆔 ID: #11, #12, #13\n\n"
        "Ketik /list untuk melihat daftar lengkap.",
        parse_mode="HTML",
    )


def test_add_applies_optional_due_date_to_batch():
    service = FakeTaskService()
    service.add_many_once = Mock(return_value=[11, 12])
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        update_id=987657,
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(
        handlers.cmd_add(
            update,
            SimpleNamespace(args=["task1,", "task2", "--due", "2026-12-10"]),
        )
    )

    service.add_many_once.assert_called_once_with(
        42, ["task1", "task2"], 987657, due_date="2026-12-10"
    )
    update.message.reply_text.assert_awaited_once_with(
        "✨ <b>TASK DITAMBAHKAN</b>\n"
        "━━━━━━━━━━━━━━━━\n"
        "📌 Jumlah: <b>2</b>\n"
        "🆔 ID: #11, #12\n"
        "⏰ Tenggat bersama: <b>2026-12-10</b>\n\n"
        "Ketik /list untuk melihat daftar lengkap.",
        parse_mode="HTML",
    )


def test_add_rejects_invalid_deadline_format():
    service = FakeTaskService()
    service.add_many_once = Mock()
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        update_id=987658,
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(
        handlers.cmd_add(
            update,
            SimpleNamespace(args=["task", "--due", "10-12-2026"]),
        )
    )

    service.add_many_once.assert_not_called()
    update.message.reply_text.assert_awaited_once_with("Tenggat harus memakai format YYYY-MM-DD.")


def test_add_rejects_empty_item_without_saving():
    service = FakeTaskService()
    service.add_many_once = Mock()
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        update_id=987656,
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_add(update, SimpleNamespace(args=["task1,,task3"])))

    service.add_many_once.assert_not_called()
    update.message.reply_text.assert_awaited_once_with(
        "Setiap task harus berisi teks dan dipisahkan koma."
    )
