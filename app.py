"""Entrypoint Flask untuk webhook Telegram."""

import asyncio
import logging

from flask import Flask, Response, jsonify, request
from telegram import Update

from bot_handlers import build_application
from config import BOT_TOKEN
from database import db_init_database

LOGGER = logging.getLogger(__name__)
app = Flask(__name__)

db_init_database()
telegram_application = build_application()
telegram_initialization_error = None
try:
    asyncio.run(telegram_application.initialize())
except Exception as exc:
    telegram_initialization_error = exc
    LOGGER.exception("telegram_application_initialize_failed")


@app.get("/healthz")
def healthz():
    """Endpoint kesehatan untuk keep-alive."""
    return "ok", 200


@app.post("/webhook/<token>")
def webhook(token: str):
    """Terima update Telegram dan teruskan ke application."""
    if token != BOT_TOKEN:
        LOGGER.warning("webhook_invalid_token")
        return jsonify(error="invalid token"), 403
    update = Update.de_json(request.get_json(force=True, silent=True), telegram_application.bot)
    if update is None:
        LOGGER.warning("webhook_invalid_update")
        return jsonify(error="invalid update"), 400
    LOGGER.info(
        "webhook_update user_id=%s type=%s",
        getattr(update.effective_user, "id", None),
        update.update_id,
    )
    try:
        asyncio.run(telegram_application.process_update(update))
    except Exception:
        LOGGER.exception("webhook_processing_failed")
    return Response(status=200)


# Nama yang umum dipakai untuk WSGI.
application = app
