"""Telegram processor tests use an in-memory application stub only."""

import asyncio
import threading
from types import SimpleNamespace

from telegram.ext import Application

from telegram_handlers.processor import TelegramUpdateProcessor


def test_processor_accepts_real_telegram_application_without_network_calls():
    application = Application.builder().token("123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi").build()
    processor = TelegramUpdateProcessor(application)

    try:
        assert processor.application is application
    finally:
        processor.close()


def test_processor_initializes_once_and_dispatches_updates_concurrently():
    class FakeApplication:
        def __init__(self):
            self.initialize_count = 0
            self.completed = []

        async def initialize(self):
            self.initialize_count += 1
            await asyncio.sleep(0)

        async def process_update(self, update):
            if update.update_id == 1:
                await asyncio.sleep(0.15)
            self.completed.append(update.update_id)

        async def shutdown(self):
            return None

    application = FakeApplication()
    processor = TelegramUpdateProcessor(application)
    completion = threading.Event()
    errors = []

    def finished(error):
        if error is not None:
            errors.append(error)
        if len(application.completed) == 2:
            completion.set()

    try:
        processor.submit(
            SimpleNamespace(update_id=1, effective_user=SimpleNamespace(id=42)),
            finished,
        )
        processor.submit(
            SimpleNamespace(update_id=2, effective_user=SimpleNamespace(id=42)),
            finished,
        )

        assert completion.wait(timeout=2)
        assert errors == []
        assert application.initialize_count == 1
        assert application.completed == [2, 1]
        assert processor.pending_count == 0
    finally:
        processor.close()


def test_processor_respects_configured_concurrency_limit():
    class FakeApplication:
        def __init__(self):
            self.active = 0
            self.max_active = 0
            self.completed = 0

        async def initialize(self):
            return None

        async def process_update(self, update):
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            await asyncio.sleep(0.02)
            self.active -= 1
            self.completed += 1

        async def shutdown(self):
            return None

    application = FakeApplication()
    processor = TelegramUpdateProcessor(application)
    completion = threading.Event()

    def finished(_error):
        if application.completed == 8:
            completion.set()

    try:
        for update_id in range(8):
            processor.submit(
                SimpleNamespace(update_id=update_id, effective_user=SimpleNamespace(id=42)),
                finished,
            )

        assert completion.wait(timeout=2)
        assert application.max_active == 5
    finally:
        processor.close()
