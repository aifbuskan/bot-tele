"""Entrypoint Flask untuk webhook Telegram."""

import logging
import threading
import time
from datetime import timedelta
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory
from telegram import Update

from api import api as dashboard_api
from config import (
    BOT_TOKEN,
    FLASK_SECRET_KEY,
    SESSION_COOKIE_SAMESITE,
    SESSION_COOKIE_SECURE,
)
from database import db_init_database
from services.update_deduplicator import UpdateDeduplicator
from telegram_handlers.application import build_application
from telegram_handlers.processor import TelegramUpdateProcessor, command_name_for_update
from telemetry import log_timing

LOGGER = logging.getLogger(__name__)
app = Flask(__name__)
app.secret_key = FLASK_SECRET_KEY
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE=SESSION_COOKIE_SAMESITE,
    SESSION_COOKIE_SECURE=SESSION_COOKIE_SECURE,
    PERMANENT_SESSION_LIFETIME=timedelta(days=7),
)
app.register_blueprint(dashboard_api)
FRONTEND_DIST = Path(__file__).resolve().parent / "frontend" / "dist"

db_init_database()


@app.after_request
def add_dashboard_cors_headers(response: Response) -> Response:
    """Allow credentialed dashboard requests only from configured origins."""
    origin = request.headers.get("Origin", "").rstrip("/")
    if request.path.startswith("/api/") and origin and origin in dashboard_api_origins():
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-CSRF-Token"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PATCH, DELETE, OPTIONS"
        response.headers.add("Vary", "Origin")
    return response


def dashboard_api_origins() -> set[str]:
    """Return the exact origin allowlist used by dashboard login and CSRF."""
    from config import BASE_URL, DASHBOARD_ORIGINS

    origins = set(DASHBOARD_ORIGINS)
    if BASE_URL:
        origins.add(BASE_URL)
    return origins


telegram_application = None
application_lock = threading.Lock()
processor_lock = threading.Lock()
telegram_processor: TelegramUpdateProcessor | None = None
update_deduplicator = UpdateDeduplicator()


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


def get_telegram_processor(application) -> TelegramUpdateProcessor:
    """Return one asyncio processor for the current WSGI process."""
    global telegram_processor
    if telegram_processor is None:
        with processor_lock:
            if telegram_processor is None:
                telegram_processor = TelegramUpdateProcessor(application)
    return telegram_processor


@app.get("/healthz")
def healthz():
    """Endpoint kesehatan untuk keep-alive."""
    return "ok", 200


@app.get("/")
def dashboard():
    """Serve the built React dashboard when it is available."""
    index_file = FRONTEND_DIST / "index.html"
    if not index_file.is_file():
        return "Dashboard not built. Run `npm run build` in frontend/.", 503
    return send_from_directory(FRONTEND_DIST, "index.html")


@app.get("/assets/<path:filename>")
def dashboard_asset(filename: str):
    """Serve Vite-built static assets without touching webhook routes."""
    return send_from_directory(FRONTEND_DIST / "assets", filename)


@app.post("/webhook/<token>")
def webhook(token: str):
    """Terima update, balas HTTP 200 segera, lalu proses update di background."""
    request_started = time.perf_counter()
    log_timing("webhook_received")
    if not BOT_TOKEN or token != BOT_TOKEN:
        LOGGER.warning("webhook_invalid_token")
        return jsonify(error="invalid token"), 403

    parse_started = time.perf_counter()
    try:
        application = get_telegram_application()
        payload = request.get_json(force=True, silent=True)
        update = Update.de_json(payload, application.bot)
    except Exception as exc:
        LOGGER.warning("webhook_request_rejected error_type=%s", type(exc).__name__)
        return jsonify(error="invalid update"), 400

    if update is None:
        LOGGER.warning("webhook_invalid_update")
        return jsonify(error="invalid update"), 400
    user_id = getattr(update.effective_user, "id", None)
    command_name = command_name_for_update(update)
    log_timing(
        "update_parsed",
        (time.perf_counter() - parse_started) * 1000,
        update_id=update.update_id,
        user_id=user_id,
        command=command_name,
        update_type="message" if getattr(update, "effective_message", None) else "other",
    )

    if not update_deduplicator.mark_seen(update.update_id):
        log_timing(
            "webhook_duplicate_update",
            update_id=update.update_id,
            user_id=user_id,
        )
        log_timing(
            "webhook_response_sent",
            (time.perf_counter() - request_started) * 1000,
            update_id=update.update_id,
            user_id=user_id,
            command=command_name,
            status=200,
        )
        return Response(status=200)

    def completed(error: BaseException | None) -> None:
        if error is not None:
            update_deduplicator.forget(update.update_id)

    try:
        processor = get_telegram_processor(application)
        processor.submit(update, completed, command_name)
        pending_count = processor.pending_count
    except Exception as exc:
        update_deduplicator.forget(update.update_id)
        LOGGER.error(
            "webhook_schedule_failed update_id=%s error_type=%s",
            update.update_id,
            type(exc).__name__,
        )
        return Response(status=200)

    log_timing(
        "webhook_accepted",
        (time.perf_counter() - request_started) * 1000,
        update_id=update.update_id,
        user_id=user_id,
        command=command_name,
        pending_update_count=pending_count,
    )
    log_timing(
        "webhook_response_sent",
        (time.perf_counter() - request_started) * 1000,
        update_id=update.update_id,
        user_id=user_id,
        command=command_name,
        status=200,
    )
    return Response(status=200)


application = app
