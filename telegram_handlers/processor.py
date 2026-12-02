"""Persistent asyncio adapter for processing Telegram updates in Flask."""

import asyncio
import concurrent.futures
import threading

from telegram import Update
from telegram.ext import Application


class TelegramUpdateProcessor:
    """Run one Telegram Application on a persistent event loop thread."""

    def __init__(self, application: Application) -> None:
        self.application = application
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="telegram-update-loop",
        )
        self.thread.start()
        self.initialized = False

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def initialize(self) -> None:
        """Initialize the Telegram Application once on its event loop."""
        if self.initialized:
            return
        future = asyncio.run_coroutine_threadsafe(self.application.initialize(), self.loop)
        try:
            future.result(timeout=30)
            self.initialized = True
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise

    def process(self, update: Update) -> None:
        """Process one update on the persistent event loop."""
        if not self.initialized:
            self.initialize()

        future = asyncio.run_coroutine_threadsafe(
            self.application.process_update(update),
            self.loop,
        )
        future.result(timeout=30)

    def close(self) -> None:
        """Shut down the application and stop the event loop."""
        if self.initialized:
            future = asyncio.run_coroutine_threadsafe(
                self.application.shutdown(),
                self.loop,
            )
            future.result(timeout=30)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)
