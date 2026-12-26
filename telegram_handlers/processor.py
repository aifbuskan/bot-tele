"""Persistent asyncio adapter for processing Telegram updates in Flask."""

import asyncio
import concurrent.futures
import logging
import re
import threading
import time
from collections.abc import Callable

from telegram import Update
from telegram.ext import Application

from config import TELEGRAM_UPDATE_CONCURRENCY
from telemetry import command_context, log_timing, update_id_context, user_id_context

LOGGER = logging.getLogger(__name__)


class TelegramUpdateProcessor:
    """Schedule updates on one application-owned asyncio loop."""

    def __init__(self, application: Application) -> None:
        self.application = application
        self.loop = asyncio.new_event_loop()
        self._loop_ready = threading.Event()
        self._count_lock = threading.Lock()
        self._pending_count = 0
        self._initialized = False
        self._initialize_lock: asyncio.Lock | None = None
        self._dispatch_semaphore: asyncio.Semaphore | None = None
        self.thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="telegram-update-loop",
        )
        self.thread.start()
        self._loop_ready.wait()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self._initialize_lock = asyncio.Lock()
        self._dispatch_semaphore = asyncio.Semaphore(TELEGRAM_UPDATE_CONCURRENCY)
        self._loop_ready.set()
        self.loop.run_forever()

    @property
    def pending_count(self) -> int:
        """Return updates scheduled but not yet finished in this WSGI process."""
        with self._count_lock:
            return self._pending_count

    async def _initialize_once(self) -> None:
        if self._initialize_lock is None:
            raise RuntimeError("Telegram event loop is not ready")
        async with self._initialize_lock:
            if not self._initialized:
                started = time.perf_counter()
                log_timing("application_initialize_start")
                await self.application.initialize()
                self._initialized = True
                log_timing(
                    "application_initialize_end",
                    (time.perf_counter() - started) * 1000,
                )

    async def _process_update(self, update: Update, command_name: str | None) -> None:
        update_token = update_id_context.set(update.update_id)
        user_token = user_id_context.set(getattr(update.effective_user, "id", None))
        command_token = command_context.set(command_name)
        try:
            if self._dispatch_semaphore is None:
                raise RuntimeError("Telegram dispatch semaphore is not ready")
            queued_at = time.perf_counter()
            async with self._dispatch_semaphore:
                log_timing(
                    "handler_dispatch_queue_wait",
                    (time.perf_counter() - queued_at) * 1000,
                )
                await self._initialize_once()
                started = time.perf_counter()
                log_timing("handler_dispatch_start")
                await self.application.process_update(update)
                log_timing("handler_dispatch_end", (time.perf_counter() - started) * 1000)
        finally:
            user_id_context.reset(user_token)
            update_id_context.reset(update_token)
            command_context.reset(command_token)

    def submit(
        self,
        update: Update,
        on_complete: Callable[[BaseException | None], None],
        command_name: str | None = None,
    ) -> concurrent.futures.Future:
        """Schedule one update without waiting for its handler or network calls."""
        with self._count_lock:
            self._pending_count += 1
            pending_count = self._pending_count
        scheduled_at = time.perf_counter()
        log_timing(
            "update_scheduled",
            pending_update_count=pending_count,
            update_id=update.update_id,
            user_id=getattr(update.effective_user, "id", None),
        )
        try:
            future = asyncio.run_coroutine_threadsafe(
                self._process_update(update, command_name),
                self.loop,
            )
        except RuntimeError:
            with self._count_lock:
                self._pending_count -= 1
            raise

        def finish(completed: concurrent.futures.Future) -> None:
            error = (
                completed.exception()
                if not completed.cancelled()
                else RuntimeError("Update processing was cancelled")
            )
            with self._count_lock:
                self._pending_count -= 1
                remaining = self._pending_count
            log_timing(
                "update_processing_finished",
                (time.perf_counter() - scheduled_at) * 1000,
                pending_update_count=remaining,
                status="error" if error else "ok",
                update_id=update.update_id,
                user_id=getattr(update.effective_user, "id", None),
                command=command_name,
            )
            if error is not None:
                LOGGER.error(
                    "webhook_processing_failed update_id=%s error_type=%s",
                    update.update_id,
                    type(error).__name__,
                )
            on_complete(error)

        future.add_done_callback(finish)
        return future

    def close(self) -> None:
        """Shut down the application and stop its event loop."""
        if self._initialized:
            future = asyncio.run_coroutine_threadsafe(
                self.application.shutdown(),
                self.loop,
            )
            future.result(timeout=30)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)


def command_name_for_update(update: Update) -> str | None:
    """Extract only the command token for diagnostic metadata."""
    message = getattr(update, "effective_message", None)
    text = getattr(message, "text", None)
    if not isinstance(text, str):
        return None
    match = re.match(r"^/([a-z0-9_]+)(?:@[a-z0-9_]+)?(?:\s|$)", text, re.IGNORECASE)
    return match.group(1).lower() if match else None
