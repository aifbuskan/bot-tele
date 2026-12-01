"""Tests for the Groq client and Telegram command integration."""

import asyncio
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

    assert ai_service.ask_groq("Bantu buat rencana") == "Jawaban singkat"
    assert captured["url"] == ai_service.GROQ_CHAT_COMPLETIONS_URL
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["json"]["model"] == "test-model"
    assert captured["json"]["messages"][1] == {
        "role": "user",
        "content": "Bantu buat rencana",
    }
    assert captured["timeout"] == (5, 20)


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

    async def fake_to_thread(function, prompt):
        assert function is bot_handlers.ask_groq
        assert prompt == "Bantu susun prioritas"
        return "Mulai dari tugas paling mendesak."

    async def reply_text(text):
        replies.append(text)

    monkeypatch.setattr(bot_handlers.asyncio, "to_thread", fake_to_thread)
    bot_handlers.ASK_LIMIT.pop(77, None)
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=77),
        message=SimpleNamespace(reply_text=reply_text),
    )
    context = SimpleNamespace(args=["Bantu", "susun", "prioritas"])

    asyncio.run(bot_handlers.cmd_ask(update, context))

    assert replies == ["Mulai dari tugas paling mendesak."]
