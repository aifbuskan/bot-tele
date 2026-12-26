"""Telegram Application composition and handler registration."""

import time

from telegram.ext import Application, CommandHandler, MessageHandler, filters

from config import BOT_TOKEN, TELEGRAM_UPDATE_CONCURRENCY
from telegram_handlers.commands import CommandHandlers
from telemetry import command_context, log_timing


def _timed_handler(command: str, callback):
    async def run(update, context) -> None:
        token = command_context.set(command)
        started = time.perf_counter()
        log_timing("handler_start")
        try:
            await callback(update, context)
            log_timing("response_sent")
        finally:
            log_timing("handler_complete", (time.perf_counter() - started) * 1000)
            command_context.reset(token)

    return run


def build_application() -> Application:
    """Compose handlers without exposing database or parsing internals."""
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN belum dikonfigurasi")

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .concurrent_updates(TELEGRAM_UPDATE_CONCURRENCY)
        .build()
    )
    handlers = CommandHandlers()
    command_callbacks = {
        "start": handlers.cmd_start,
        "help": handlers.cmd_help,
        "add": handlers.cmd_add,
        "list": handlers.cmd_list,
        "pending": handlers.cmd_pending,
        "done": handlers.cmd_done,
        "edit": handlers.cmd_edit,
        "delete": handlers.cmd_delete,
        "stats": handlers.cmd_stats,
        "story": handlers.cmd_story,
        "note": handlers.cmd_note,
        "archive": handlers.cmd_archive,
        "ask": handlers.cmd_ask,
        "recap": handlers.cmd_recap,
        "ping": handlers.cmd_ping,
    }
    for command, callback in command_callbacks.items():
        application.add_handler(CommandHandler(command, _timed_handler(command, callback)))
    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND, _timed_handler("message", handlers.cmd_unknown)
        )
    )
    application.add_handler(
        MessageHandler(filters.COMMAND, _timed_handler("unknown", handlers.cmd_unknown))
    )
    return application
