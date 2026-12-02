"""Tests for the Groq client and Telegram command integration."""

import asyncio
import json
from types import SimpleNamespace

import pytest
import requests

import ai_service
import bot_handlers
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

    monkeypatch.setattr(ai_service, "GROQ_API_KEY", "test-key")
    monkeypatch.setattr(ai_service, "GROQ_MODEL", "test-model")
    monkeypatch.setattr(ai_service.requests, "post", fake_post)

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

    monkeypatch.setattr(ai_service, "GROQ_API_KEY", "test-key")
    monkeypatch.setattr(ai_service.requests, "post", fake_post)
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


def test_ask_groq_requires_api_key(monkeypatch):
    monkeypatch.setattr(ai_service, "GROQ_API_KEY", "")

    with pytest.raises(GroqNotConfiguredError):
        ai_service.ask_groq("Pertanyaan")


def test_ask_groq_hides_provider_errors(monkeypatch):
    def fail_request(*args, **kwargs):
        raise requests.Timeout("provider detail")

    monkeypatch.setattr(ai_service, "GROQ_API_KEY", "test-key")
    monkeypatch.setattr(ai_service.requests, "post", fail_request)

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

    async def fake_to_thread(function, prompt, tasks, completed_tasks):
        assert function is bot_handlers.ask_groq
        assert prompt == "Bantu susun prioritas"
        assert tasks == [current_task]
        assert completed_tasks == [current_done_task, archived_done_task]
        return "Mulai dari tugas paling mendesak."

    async def reply_text(text):
        replies.append(text)

    monkeypatch.setattr(bot_handlers.asyncio, "to_thread", fake_to_thread)
    monkeypatch.setattr(bot_handlers.time, "strftime", lambda *args: "2026-12")

    def fake_list_tasks(user_id):
        assert user_id == 77
        return [current_task, current_done_task]

    monkeypatch.setattr(bot_handlers, "db_list_tasks", fake_list_tasks)

    def fake_list_done_tasks(user_id):
        assert user_id == 77
        return [current_done_task, archived_done_task]

    monkeypatch.setattr(bot_handlers, "db_list_done_tasks", fake_list_done_tasks)
    bot_handlers.ASK_LIMIT.pop(77, None)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=77),
        message=SimpleNamespace(reply_text=reply_text),
    )
    context = SimpleNamespace(args=["Bantu", "susun", "prioritas"])

    asyncio.run(bot_handlers.cmd_ask(update, context))

    assert replies == [
        "Mengirim pertanyaan, task aktif bulan ini, dan seluruh task selesai termasuk arsip "
        "ke Groq untuk konteks.",
        "Mulai dari tugas paling mendesak.",
    ]
