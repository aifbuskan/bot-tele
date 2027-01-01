"""Unit test handler command through the application service boundary."""

import asyncio
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from telegram_handlers.commands import CommandHandlers, _format_recap_answer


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


class FakeStoryService:
    def __init__(self):
        self.current_date = date(2026, 12, 3)

    def today(self):
        return self.current_date


def test_list_includes_tasks_from_different_months(monkeypatch):
    service = FakeTaskService()
    service.active = [
        {
            "id": 1,
            "created_at": "2025-11-30 10:00:00",
            "status": "done",
            "task_text": "Task lama",
            "done_at": "2025-12-01 02:00:00",
            "due_date": "2025-12-05",
        },
        {
            "id": 2,
            "created_at": "2026-12-01 10:00:00",
            "status": "pending",
            "task_text": "Task baru",
        },
        {
            "id": 3,
            "created_at": "2025-11-29 10:00:00",
            "status": "done",
            "task_text": "Task selesai lebih lama",
            "done_at": "2025-12-01 01:00:00",
        },
    ]
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_list(update, SimpleNamespace()))

    message = update.message.reply_text.await_args.args[0]
    assert "📋 <b>TASK AKTIF · 3</b>" in message
    assert "⬜ <b>BELUM SELESAI · 1</b>" in message
    assert "✅ <b>SUDAH SELESAI · 2</b>" in message
    assert "Task lama" in message
    assert "Tenggat 05-12-2025" in message
    assert "Task baru" in message
    assert "Task selesai lebih lama" in message
    assert "<b>Desember 2026</b>" in message
    assert "<b>Desember 2025</b>" in message
    assert "<b>01 Des</b>" in message
    assert "· 09:00" in message
    assert "· 08:00" in message
    assert message.index("BELUM SELESAI") < message.index("SUDAH SELESAI")
    assert message.index("Desember 2026") < message.index("Task baru")
    assert message.index("Desember 2025") < message.index("Task lama")
    assert message.index("Task lama") < message.index("Task selesai lebih lama")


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
        "Belum ada task yang perlu diselesaikan. Tambahkan dengan /add <teks>."
    )


def test_archive_shows_completion_timestamp_for_done_tasks():
    service = FakeTaskService()
    service.all_archive = [
        {
            "original_id": 8,
            "created_at": "2025-12-31 16:00:00",
            "done_at": "2025-12-31 17:30:00",
            "status": "done",
            "task_text": "Tutup laporan tahunan",
        }
    ]
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_archive(update, SimpleNamespace(args=[])))

    message = update.message.reply_text.await_args.args[0]
    assert "Tutup laporan tahunan" in message
    assert "Selesai 01-01-2026 00:30" in message


def test_monthly_recap_discloses_ai_data_and_generates_current_month(monkeypatch):
    recap_data = {
        "tasks": [
            {
                "created_in_month": True,
                "completed_in_month": False,
                "status": "pending",
                "created_at": "2026-12-10 09:00:00",
                "done_at": None,
                "task_text": "Belajar Python",
            }
        ],
        "stories": [{"note_date": "2026-12-10", "note_text": "Hari yang baik"}],
        "stats": {
            "tasks_created": 1,
            "tasks_pending": 1,
            "tasks_created_and_done": 0,
            "tasks_completed": 0,
            "stories_count": 1,
        },
    }

    class RecapTaskService(FakeTaskService):
        def monthly_recap_data(self, user_id, month, today):
            assert user_id == 42
            assert month == "2026-12"
            assert today == date(2026, 12, 3)
            return recap_data

    async def fake_to_thread(function, month, stats, tasks, stories):
        assert function.__name__ == "create_monthly_recap"
        assert month == "2026-12"
        assert stats == recap_data["stats"]
        assert tasks == recap_data["tasks"]
        assert stories == recap_data["stories"]
        return "Rekap Desember: kamu mulai belajar Python."

    monkeypatch.setattr("telegram_handlers.commands.asyncio.to_thread", fake_to_thread)
    handlers = CommandHandlers(RecapTaskService(), FakeStoryService())
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_recap(update, SimpleNamespace(args=[])))

    replies = [call.args[0] for call in update.message.reply_text.await_args_list]
    assert "ke Groq" in replies[0]
    assert "REKAP DESEMBER 2026" in replies[1]
    assert update.message.reply_text.await_args_list[1].kwargs["parse_mode"] == "HTML"


def test_recap_answer_is_structured_and_html_safe():
    lines = _format_recap_answer(
        "## Pencapaian\n**Belajar <Python>**\n- Tetap konsisten",
        "Desember 2026",
        {
            "tasks_created": 3,
            "tasks_pending": 1,
            "tasks_completed": 2,
            "stories_count": 4,
        },
    )

    text = "\n".join(lines)
    assert "📊 <b>RINGKASAN</b>" in text
    assert "<b>Belajar &lt;Python&gt;</b>" in text
    assert "• Tetap konsisten" in text
    assert "<b>Pencapaian</b>" in text


def test_monthly_recap_reports_empty_month_before_ai_request(monkeypatch):
    class EmptyRecapTaskService(FakeTaskService):
        def monthly_recap_data(self, user_id, month, today):
            return {"tasks": [], "stories": [], "stats": {}}

    handlers = CommandHandlers(EmptyRecapTaskService(), FakeStoryService())
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_recap(update, SimpleNamespace(args=["2026-11"])))

    update.message.reply_text.assert_awaited_once()
    assert "Belum ada data task atau story" in update.message.reply_text.await_args.args[0]


def test_done_accepts_multiple_ids_and_reports_missing():
    service = FakeTaskService()
    service.mark_many_done = Mock(return_value={"done": [1, 3], "not_found": [99]})
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_done(update, SimpleNamespace(args=["1", "3,99"])))

    service.mark_many_done.assert_called_once_with(42, [1, 3, 99])
    update.message.reply_text.assert_awaited_once()
    reply = update.message.reply_text.await_args.args[0]
    assert "#1" in reply and "#3" in reply and "#99" in reply


def test_done_rejects_non_numeric_multi_id():
    service = FakeTaskService()
    service.mark_many_done = Mock()
    handlers = CommandHandlers(service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_done(update, SimpleNamespace(args=["1", "abc"])))

    service.mark_many_done.assert_not_called()
    update.message.reply_text.assert_awaited_once_with(
        "ID harus berupa angka. Contoh: /done 3 atau /done 1 3 5."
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
            "done_at": "2026-12-31 17:30:00",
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
    assert "<b>Belum selesai · #1</b>" in message
    assert "<b>Selesai · #2</b>" in message
    assert "   Dibuat 30-12-2026 · Selesai 01-01-2027 00:30 · Tenggat 05-01-2027" in message
    assert "Task &lt;selesai&gt;" in message
    assert not any(symbol in message for symbol in ("🗄️", "📅", "🗓", "✅", "⬜", "⏰"))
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
        "Task tidak ditemukan atau bukan milikmu." in update.message.reply_text.await_args.args[0]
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

    update.message.reply_text.assert_awaited_once_with("Task tidak ditemukan atau bukan milikmu.")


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
    assert "<b>TASK AKTIF</b>" in message
    assert "Jumlah      <b>5</b>" in message
    assert "<b>TASK DIARSIPKAN</b>" in message
    assert "Jumlah      <b>9</b>" in message
    assert "Progres selesai: <b>57%</b>" in message
    assert "8/14 task" in message


def test_story_saves_entry_with_configured_local_date():
    service = FakeStoryService()
    service.add = Mock(return_value=15)
    handlers = CommandHandlers(story_service=service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_story(update, SimpleNamespace(args=["Hari", "yang", "baik"])))

    service.add.assert_called_once_with(42, date(2026, 12, 3), "Hari yang baik")
    update.message.reply_text.assert_awaited_once_with("✨ Story hari ini tersimpan (#15).")


def test_story_ai_summarizes_today_entries_with_good_and_bad(monkeypatch):
    service = FakeStoryService()
    service.list = Mock(
        return_value=[
            {"id": 8, "note_date": "2026-12-03", "note_text": "Berhasil menyelesaikan proyek"},
            {"id": 7, "note_date": "2026-12-03", "note_text": "Masih merasa lelah"},
        ]
    )

    async def fake_to_thread(function, story_date, stories):
        assert function.__name__ == "summarize_daily_stories"
        assert story_date == "2026-12-03"
        assert len(stories) == 2
        return "Hal baik: proyek selesai.\nHal buruk: merasa lelah."

    monkeypatch.setattr("telegram_handlers.commands.asyncio.to_thread", fake_to_thread)
    handlers = CommandHandlers(story_service=service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_story(update, SimpleNamespace(args=["ai"])))

    service.list.assert_called_once_with(42, date(2026, 12, 3))
    replies = [call.args[0] for call in update.message.reply_text.await_args_list]
    assert "ke Groq" in replies[0]
    assert "Hal baik: proyek selesai." in replies[1]


def test_story_ai_rejects_future_date():
    service = FakeStoryService()
    handlers = CommandHandlers(story_service=service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_story(update, SimpleNamespace(args=["ai", "2026-12-04"])))

    update.message.reply_text.assert_awaited_once_with(
        "Ringkasan untuk tanggal mendatang belum tersedia."
    )


def test_story_shows_entries_for_requested_date_as_plain_text():
    service = FakeStoryService()
    service.list = Mock(
        return_value=[
            {"id": 8, "note_text": "Story kedua"},
            {"id": 7, "note_text": "<script>alert(1)</script>"},
        ]
    )
    handlers = CommandHandlers(story_service=service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_story(update, SimpleNamespace(args=["2026-12-02"])))

    service.list.assert_called_once_with(42, date(2026, 12, 2))
    message = update.message.reply_text.await_args.args[0]
    assert "STORY · 02-12-2026" in message
    assert "#7 · <script>alert(1)</script>" in message
    assert "#8 · Story kedua" in message
    assert message.index("<script>") < message.index("Story kedua")
    assert "parse_mode" not in update.message.reply_text.await_args.kwargs


def test_story_edit_uses_story_id_and_new_text():
    service = FakeStoryService()
    service.edit = Mock(return_value=True)
    handlers = CommandHandlers(story_service=service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_story(update, SimpleNamespace(args=["edit", "19", "Teks", "baru"])))

    service.edit.assert_called_once_with(42, 19, "Teks baru")
    update.message.reply_text.assert_awaited_once_with("✏️ Story #19 berhasil diperbarui.")


def test_story_delete_rejects_story_owned_by_another_user():
    service = FakeStoryService()
    service.delete = Mock(return_value=False)
    handlers = CommandHandlers(story_service=service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_story(update, SimpleNamespace(args=["delete", "19"])))

    service.delete.assert_called_once_with(42, 19)
    update.message.reply_text.assert_awaited_once_with("ID tidak ditemukan atau bukan milikmu.")


def test_story_empty_state_and_invalid_date_are_actionable():
    service = FakeStoryService()
    service.list = Mock(return_value=[])
    handlers = CommandHandlers(story_service=service)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_story(update, SimpleNamespace(args=[])))
    service.list.assert_called_once_with(42, date(2026, 12, 3))
    update.message.reply_text.assert_awaited_once_with(
        "Belum ada story untuk hari ini. Tulis dengan /story <teks>."
    )
    update.message.reply_text.reset_mock()
    asyncio.run(handlers.cmd_story(update, SimpleNamespace(args=["2026-02-30"])))
    update.message.reply_text.assert_awaited_once_with(
        "Tanggal tidak valid. Gunakan format YYYY-MM-DD."
    )


def test_help_promotes_story_and_recap_not_note():
    handlers = CommandHandlers(FakeTaskService(), FakeStoryService())
    update = SimpleNamespace(message=SimpleNamespace(reply_text=AsyncMock()))

    asyncio.run(handlers.cmd_help(update, SimpleNamespace()))

    help_text = update.message.reply_text.await_args.args[0]
    assert "<b>Story</b>" in help_text
    assert "/story" in help_text
    assert "/recap [YYYY-MM]" in help_text
    assert "/note" not in help_text


def test_note_alias_displays_migration_guidance_then_runs_story():
    stories = FakeStoryService()
    stories.add = Mock(return_value=16)
    handlers = CommandHandlers(story_service=stories)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=42),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )

    asyncio.run(handlers.cmd_note(update, SimpleNamespace(args=["Momen", "lama"])))

    assert (
        update.message.reply_text.await_args_list[0]
        .args[0]
        .startswith("Perintah /note telah diganti")
    )
    assert update.message.reply_text.await_args_list[1].args[0] == (
        "✨ Story hari ini tersimpan (#16)."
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
    update.message.reply_text.assert_awaited_once_with(
        "Tanggal tenggat tidak valid. Gunakan format YYYY-MM-DD."
    )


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
