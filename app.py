"""Entrypoint Flask untuk webhook Telegram."""

# asyncio dipakai untuk menjalankan coroutine python-telegram-bot per request.
import asyncio

# logging mencatat event webhook tanpa menulis isi task sebagai data sensitif.
import logging

# Komponen Flask mengirim response HTTP kepada Telegram dan menerima webhook JSON.
from flask import Flask, Response, jsonify, request

# Update mengubah payload Telegram JSON menjadi objek Update resmi library.
from telegram import Update

# Fungsi pembuat application dan konstanta/DB berikut dipisahkan per modul.
from config import BOT_TOKEN
from database import db_init_database
from services.update_deduplicator import UpdateDeduplicator
from telegram_handlers.application import build_application

LOGGER = logging.getLogger(__name__)
app = Flask(__name__)

# Inisialisasi tabel database saat modul WSGI dimuat.
db_init_database()
# Bangun Application Telegram beserta seluruh CommandHandler.
telegram_application = build_application()
update_deduplicator = UpdateDeduplicator()

try:
    asyncio.run(telegram_application.initialize())
except Exception:
    LOGGER.exception("telegram_application_initialization_failed")


@app.get("/healthz")
def healthz():
    """Endpoint kesehatan untuk keep-alive."""
    # Response sederhana digunakan daily_job untuk menjaga web app tetap aktif.
    return "ok", 200


@app.post("/webhook/<token>")
def webhook(token: str):
    """Terima update Telegram dan teruskan ke application."""
    # Bandingkan token URL dengan BOT_TOKEN sebagai defense-in-depth.
    if token != BOT_TOKEN:
        LOGGER.warning("webhook_invalid_token")
        return jsonify(error="invalid token"), 403

    # Parse payload POST; silent=True menjaga payload gagal tidak melempar exception JSON.
    update = Update.de_json(request.get_json(force=True, silent=True), telegram_application.bot)
    if update is None:
        LOGGER.warning("webhook_invalid_update")
        return jsonify(error="invalid update"), 400

    if not update_deduplicator.mark_seen(update.update_id):
        LOGGER.info("webhook_duplicate_update update_id=%s", update.update_id)
        return Response(status=200)

    # Catatan log berisi user dan update ID, bukan teks task demi privasi.
    LOGGER.info(
        "webhook_update user_id=%s type=%s",
        getattr(update.effective_user, "id", None),
        update.update_id,
    )

    async def process_update() -> None:
        # Application sudah diinisialisasi sekali saat modul Flask dimuat.
        await telegram_application.process_update(update)

    try:
        # Jalankan coroutine dalam event loop khusus untuk satu HTTP request.
        asyncio.run(process_update())
    except Exception:
        # Telegram tetap menerima HTTP 200 agar error tidak dipending/dirretry berulang.
        LOGGER.exception("webhook_processing_failed")

    return Response(status=200)


# Nama application digunakan sebagai objek WSGI oleh PythonAnywhere.
application = app
