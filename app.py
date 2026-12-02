"""Entrypoint Flask untuk webhook Telegram."""

import asyncio
import logging
import threading

from flask import Flask, Response, jsonify, request
from telegram import Update

from config import BOT_TOKEN
from database import db_init_database
from services.update_deduplicator import UpdateDeduplicator
from telegram_handlers.application import build_application

LOGGER = logging.getLogger(__name__)
app = Flask(__name__)

db_init_database()
telegram_application = None
application_lock = threading.Lock()
processing_lock = threading.Lock()
update_deduplicator = UpdateDeduplicator()
application_initialized = False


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


def process_in_background(application, update: Update) -> None:
    """Process one update serially without blocking the HTTP webhook response."""
    global application_initialized

    async def process_update() -> None:
        global application_initialized
        if not application_initialized:
            await application.initialize()
            application_initialized = True
        await application.process_update(update)

    try:
        with processing_lock:
            asyncio.run(process_update())
    except Exception:
        update_deduplicator.forget(update.update_id)
        LOGGER.exception("webhook_processing_failed")


@app.get("/healthz")
def healthz():
    """Endpoint kesehatan untuk keep-alive."""
    return "ok", 200


@app.post("/webhook/<token>")
def webhook(token: str):
    """Terima update, balas HTTP 200 segera, lalu proses update di background."""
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

    if not update_deduplicator.mark_seen(update.update_id):
        LOGGER.info("webhook_duplicate_update update_id=%s", update.update_id)
        return Response(status=200)

    LOGGER.info(
        "webhook_update user_id=%s type=%s",
        getattr(update.effective_user, "id", None),
        update.update_id,
    )

    worker = threading.Thread(
        target=process_in_background,
        args=(application, update),
        daemon=True,
        name="telegram-update-worker",
    )
    worker.start()

    return Response(status=200)


application = app
