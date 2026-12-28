"""Tests for the Groq client and Telegram command integration."""

import asyncio
import json
from types import SimpleNamespace

import pytest
import requests

import ai_service
from ai_service import GroqNotConfiguredError, GroqServiceError


def test_ask_groq_sends_explicit_prompt(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "  Jawaban singkat  "}}]}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr("ai_service.GROQ_API_KEY", "test-key")
    monkeypatch.setattr("ai_service.GROQ_MODEL", "test-model")
    monkeypatch.setattr(requests, "post", fake_post)

    tasks = [
        {
            "id": 4,
            "status": "pending",
            "created_at": "2026-12-01 09:00:00",
            "task_text": "Belajar Python",
        }
    ]
    assert ai_service.ask_groq("Bantu buat rencana", tasks) == "Jawaban singkat"
    assert captured["url"] == ai_service.GROQ_CHAT_COMPLETIONS_URL
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["json"]["model"] == "test-model"
    user_message = captured["json"]["messages"][1]["content"]
    assert "Bantu buat rencana" in user_message
    assert json.dumps(tasks, ensure_ascii=False) in user_message
    assert captured["timeout"] == (5, 20)


def test_ask_groq_includes_all_completed_tasks_without_truncating(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "Sudah selesai."}}]}

    def fake_post(url, **kwargs):
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr("ai_service.GROQ_API_KEY", "test-key")
    monkeypatch.setattr(requests, "post", fake_post)
    completed_tasks = [
        {
            "id": task_id,
            "status": "done",
            "created_at": "2025-09-10 10:00:00",
            "done_at": "2025-09-11 10:00:00",
            "source": "archive",
            "task_text": f"Selesai {task_id}" + (" x" * 200 if task_id == 34 else ""),
        }
        for task_id in range(1, 35)
    ]

    ai_service.ask_groq("Apa saja yang selesai?", completed_tasks=completed_tasks)

    user_message = captured["json"]["messages"][1]["content"]
    completed_text = user_message.split(
        "Seluruh task selesai, termasuk arsip (data referensi):\n", maxsplit=1
    )[1]
    sent_tasks = json.loads(completed_text)
    assert len(sent_tasks) == 34
    assert sent_tasks[-1]["id"] == 34
    assert len(sent_tasks[-1]["task_text"]) > 300
    assert sent_tasks[-1]["done_at"] == "2025-09-11 10:00:00"


def test_monthly_recap_sends_grounded_context_and_bounds_story_text(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "Rekap bulan ini."}}]}

    def fake_post(url, **kwargs):
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr("ai_service.GROQ_API_KEY", "test-key")
    monkeypatch.setattr(requests, "post", fake_post)
    stats = {
        "tasks_created": 2,
        "tasks_pending": 1,
        "tasks_created_and_done": 1,
        "tasks_completed": 1,
        "stories_count": 2,
    }
    tasks = [
        {
            "created_in_month": True,
            "completed_in_month": False,
            "status": "pending",
            "created_at": "2026-03-02 09:00:00",
            "done_at": None,
            "task_text": "Belajar <Python>",
        }
    ]
    stories = [
        {"note_date": "2026-03-02", "note_text": "Momen pertama"},
        {"note_date": "2026-03-03", "note_text": "x" * ai_service.RECAP_CONTEXT_MAX_CHARS},
    ]

    answer = ai_service.create_monthly_recap("2026-03", stats, tasks, stories)

    assert answer == "Rekap bulan ini."
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["timeout"] == (5, 20)
    assert captured["json"]["max_tokens"] == 800
    content = captured["json"]["messages"][1]["content"]
    assert "2026-03" in content
    assert '"tasks_created": 2' in content
    assert "Belajar <Python>" in content
    assert "Momen pertama" in content
    assert '"stories": 1' in content


def test_summarize_daily_stories_requests_good_and_bad_summary(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": "Hal baik: belajar. Tantangan: lelah."}}]}

    def fake_post(url, **kwargs):
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr("ai_service.GROQ_API_KEY", "test-key")
    monkeypatch.setattr("ai_service.GROQ_MODEL", "test-model")
    monkeypatch.setattr(requests, "post", fake_post)

    answer = ai_service.summarize_daily_stories(
        "2026-12-03",
        [{"note_date": "2026-12-03", "note_text": "Hari ini berhasil belajar dan merasa lelah"}],
    )

    assert answer == "Hal baik: belajar. Tantangan: lelah."
    content = captured["json"]["messages"][1]["content"]
    assert "2026-12-03" in content
    assert "Hari ini berhasil belajar" in content
    system_prompt = captured["json"]["messages"][0]["content"]
    assert "Hal baik" in system_prompt
    assert "buruk" in system_prompt


def test_ask_groq_requires_api_key(monkeypatch):
    monkeypatch.setattr("ai_service.GROQ_API_KEY", "")

    with pytest.raises(GroqNotConfiguredError):
        ai_service.ask_groq("Pertanyaan")


def test_ask_groq_hides_provider_errors(monkeypatch):
    def fail_request(*args, **kwargs):
        raise requests.Timeout("provider detail")

    monkeypatch.setattr("ai_service.GROQ_API_KEY", "test-key")
    monkeypatch.setattr(requests, "post", fail_request)

    with pytest.raises(GroqServiceError, match="Permintaan Groq gagal"):
        ai_service.ask_groq("Pertanyaan")


def test_ask_handler_returns_answer_without_network(monkeypatch):
    replies = []

    current_task = {
        "id": 8,
        "status": "pending",
        "created_at": "2026-12-01 09:00:00",
        "task_text": "Kirim laporan",
    }
    current_done_task = {
        "id": 9,
        "status": "done",
        "created_at": "2026-12-01 10:00:00",
        "done_at": "2026-12-02 10:00:00",
        "task_text": "Selesai bulan ini",
    }
    archived_done_task = {
        "id": 7,
        "status": "done",
        "created_at": "2026-11-30 09:00:00",
        "done_at": "2026-12-01 09:00:00",
        "source": "archive",
        "task_text": "Task arsip selesai",
    }

    class FakeTaskService:
        def list_active(self, user_id):
            assert user_id == 77
            return [current_task, current_done_task]

        def list_done(self, user_id):
            assert user_id == 77
            return [current_done_task, archived_done_task]

    async def fake_to_thread(function, prompt, tasks, completed_tasks):
        assert function is ai_service.ask_groq
        assert prompt == "Bantu susun prioritas"
        assert tasks == [current_task]
        assert completed_tasks == [current_done_task, archived_done_task]
        return "Mulai dari tugas paling mendesak."

    async def reply_text(text):
        replies.append(text)

    monkeypatch.setattr("telegram_handlers.commands.asyncio.to_thread", fake_to_thread)
    monkeypatch.setattr("telegram_handlers.commands.time.strftime", lambda *args: "2026-12")

    from telegram_handlers.commands import CommandHandlers

    handlers = CommandHandlers(FakeTaskService())
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=77),
        message=SimpleNamespace(reply_text=reply_text),
    )
    context = SimpleNamespace(args=["Bantu", "susun", "prioritas"])

    asyncio.run(handlers.cmd_ask(update, context))

    assert replies == [
        "Mengirim pertanyaan, task aktif bulan ini, dan seluruh task selesai termasuk arsip "
        "ke Groq untuk konteks.",
        "Mulai dari tugas paling mendesak.",
    ]
