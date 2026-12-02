"""Entrypoint Flask untuk webhook Telegram."""

import asyncio
import logging
import threading

from flask import Flask, Response, jsonify, request
from telegram import Update

from config import BOT_TOKEN
from database import db_init_database
from telegram_handlers.application import build_application

LOGGER = logging.getLogger(__name__)
app = Flask(__name__)

db_init_database()
telegram_application = None
application_lock = threading.Lock()


def get_telegram_application():
    """Bangun Application Telegram secara lazily setelah konfigurasi tersedia."""
    global telegram_application
    if telegram_application is None:
        with application_lock:
            if telegram_application is None:
                if not BOT_TOKEN:
                    raise RuntimeError("BOT_TOKEN belum dikonfigurasi")
                telegram_application = build_application()
    return telegram_application


@app.get("/healthz")
def healthz():
    """Endpoint kesehatan untuk keep-alive."""
    return "ok", 200


@app.post("/webhook/<token>")
def webhook(token: str):
    """Terima update Telegram dan teruskan ke application."""
    if not BOT_TOKEN or token != BOT_TOKEN:
        LOGGER.warning("webhook_invalid_token")
        return jsonify(error="invalid token"), 403

    try:
        application = get_telegram_application()
        payload = request.get_json(force=True, silent=True)
        update = Update.de_json(payload, application.bot)
    except Exception:
        LOGGER.exception("webhook_request_rejected")
        return jsonify(error="invalid update"), 400

    if update is None:
        LOGGER.warning("webhook_invalid_update")
        return jsonify(error="invalid update"), 400

    LOGGER.info(
        "webhook_update user_id=%s type=%s",
        getattr(update.effective_user, "id", None),
        update.update_id,
    )

    async def process_update() -> None:
        await application.initialize()
        await application.process_update(update)

    try:
        asyncio.run(process_update())
    except Exception:
        LOGGER.exception("webhook_processing_failed")

    return Response(status=200)


application = app
