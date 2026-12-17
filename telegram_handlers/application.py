"""Telegram Application composition and handler registration."""

from telegram.ext import Application, CommandHandler, MessageHandler, filters

from config import BOT_TOKEN
from telegram_handlers.commands import CommandHandlers


def build_application() -> Application:
    """Compose handlers without exposing database or parsing internals."""
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN belum dikonfigurasi")

    application = Application.builder().token(BOT_TOKEN).build()
    handlers = CommandHandlers()
    application.add_handler(CommandHandler("start", handlers.cmd_start))
    application.add_handler(CommandHandler("help", handlers.cmd_help))
    application.add_handler(CommandHandler("add", handlers.cmd_add))
    application.add_handler(CommandHandler("list", handlers.cmd_list))
    application.add_handler(CommandHandler("pending", handlers.cmd_pending))
    application.add_handler(CommandHandler("done", handlers.cmd_done))
    application.add_handler(CommandHandler("edit", handlers.cmd_edit))
    application.add_handler(CommandHandler("delete", handlers.cmd_delete))
    application.add_handler(CommandHandler("stats", handlers.cmd_stats))
    application.add_handler(CommandHandler("note", handlers.cmd_note))
    application.add_handler(CommandHandler("archive", handlers.cmd_archive))
    application.add_handler(CommandHandler("ask", handlers.cmd_ask))
    application.add_handler(CommandHandler("ping", handlers.cmd_ping))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.cmd_unknown))
    application.add_handler(MessageHandler(filters.COMMAND, handlers.cmd_unknown))
    return application
