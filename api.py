"""Authenticated JSON API for the Telegram task dashboard."""

import hashlib
import hmac
import secrets
import time
from datetime import date, datetime
from functools import wraps
from typing import Any, Callable
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, request, session

from config import BASE_URL, BOT_TOKEN, DASHBOARD_ORIGINS, TELEGRAM_BOT_USERNAME, TZ
from database import (
    db_add_daily_note,
    db_add_tasks,
    db_delete_daily_note,
    db_delete_task,
    db_edit_daily_note,
    db_get_task_stats,
    db_list_all_archive,
    db_list_daily_notes,
    db_list_tasks,
    db_update_task,
)

api = Blueprint("api", __name__, url_prefix="/api")
TELEGRAM_LOGIN_MAX_AGE_SECONDS = 24 * 60 * 60


def _authenticated_user() -> dict[str, Any] | None:
    user = session.get("telegram_user")
    return user if isinstance(user, dict) else None


def _login_required(handler: Callable) -> Callable:
    @wraps(handler)
    def wrapped(*args, **kwargs):
        if _authenticated_user() is None:
            return jsonify(error="login_required"), 401
        return handler(*args, **kwargs)

    return wrapped


def _trusted_origin() -> bool:
    origin = request.headers.get("Origin", "").rstrip("/")
    if not origin:
        return False
    trusted_origins = set(DASHBOARD_ORIGINS)
    if BASE_URL:
        trusted_origins.add(BASE_URL)
    return origin in trusted_origins


def _csrf_valid() -> bool:
    token = session.get("csrf_token", "")
    return (
        bool(token)
        and _trusted_origin()
        and hmac.compare_digest(token, request.headers.get("X-CSRF-Token", ""))
    )


def _json_body() -> dict[str, Any] | None:
    if not request.is_json:
        return None
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else None


def _valid_iso_date(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _verify_telegram_login(payload: dict[str, Any]) -> dict[str, Any] | None:
    received_hash = payload.get("hash")
    auth_date = payload.get("auth_date")
    if not BOT_TOKEN or not isinstance(received_hash, str) or not isinstance(auth_date, (int, str)):
        return None
    try:
        auth_timestamp = int(auth_date)
        user_id = int(payload["id"])
    except (KeyError, TypeError, ValueError):
        return None

    age = time.time() - auth_timestamp
    if user_id <= 0 or age < -60 or age > TELEGRAM_LOGIN_MAX_AGE_SECONDS:
        return None

    check_values = {
        key: str(value) for key, value in payload.items() if key != "hash" and value is not None
    }
    data_check_string = "\n".join(f"{key}={check_values[key]}" for key in sorted(check_values))
    secret_key = hashlib.sha256(BOT_TOKEN.encode("utf-8")).digest()
    expected_hash = hmac.new(
        secret_key, data_check_string.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash.lower()):
        return None

    return {
        "id": user_id,
        "first_name": str(payload.get("first_name", ""))[:128],
        "last_name": str(payload.get("last_name", ""))[:128],
        "username": str(payload.get("username", ""))[:64],
        "photo_url": str(payload.get("photo_url", ""))[:2048],
    }


@api.get("/me")
def me():
    user = _authenticated_user()
    if user is None:
        return jsonify(
            authenticated=False,
            login_ready=bool(BOT_TOKEN and TELEGRAM_BOT_USERNAME),
            bot_username=TELEGRAM_BOT_USERNAME,
            timezone=TZ,
        )
    return jsonify(
        authenticated=True,
        user=user,
        csrf_token=session.get("csrf_token", ""),
        timezone=TZ,
    )


@api.post("/auth/telegram")
def telegram_login():
    if not _trusted_origin():
        return jsonify(error="untrusted_origin"), 403
    if not TELEGRAM_BOT_USERNAME:
        return jsonify(error="telegram_login_not_configured"), 503
    body = _json_body()
    if body is None:
        return jsonify(error="json_required"), 400
    user = _verify_telegram_login(body)
    if user is None:
        return jsonify(error="invalid_telegram_login"), 401

    session.clear()
    session.permanent = True
    session["telegram_user"] = user
    session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify(authenticated=True, user=user, csrf_token=session["csrf_token"], timezone=TZ)


@api.post("/auth/logout")
@_login_required
def logout():
    if not _csrf_valid():
        return jsonify(error="csrf_failed"), 403
    session.clear()
    return jsonify(authenticated=False)


@api.get("/tasks")
@_login_required
def list_tasks():
    user_id = int(_authenticated_user()["id"])
    return jsonify(tasks=db_list_tasks(user_id))


@api.post("/tasks")
@_login_required
def create_tasks():
    if not _csrf_valid():
        return jsonify(error="csrf_failed"), 403
    body = _json_body()
    if body is None:
        return jsonify(error="json_required"), 400
    task_texts = body.get("tasks")
    if task_texts is None:
        text = body.get("text", "")
        task_texts = [item.strip() for item in text.split(",")] if isinstance(text, str) else []
    if (
        not isinstance(task_texts, list)
        or not 1 <= len(task_texts) <= 10
        or any(
            not isinstance(text, str) or not text.strip() or len(text.strip()) > 500
            for text in task_texts
        )
    ):
        return (
            jsonify(error="tasks_invalid", message="Isi 1-10 task, maksimal 500 karakter."),
            400,
        )
    task_texts = [text.strip() for text in task_texts]
    due_date = body.get("due_date")
    if due_date is not None and not _valid_iso_date(due_date):
        return jsonify(error="due_date_invalid"), 400
    user_id = int(_authenticated_user()["id"])
    ids = db_add_tasks(user_id, task_texts, due_date)
    tasks = [task for task in db_list_tasks(user_id) if task["id"] in ids]
    return jsonify(tasks=tasks), 201


@api.patch("/tasks/<int:task_id>")
@_login_required
def update_task(task_id: int):
    if not _csrf_valid():
        return jsonify(error="csrf_failed"), 403
    body = _json_body()
    if body is None or not body:
        return jsonify(error="json_required"), 400
    user_id = int(_authenticated_user()["id"])
    task_text = body.get("task_text")
    if "task_text" in body and (
        not isinstance(task_text, str) or not task_text.strip() or len(task_text.strip()) > 500
    ):
        return jsonify(error="task_text_invalid"), 400
    status = body.get("status")
    if "status" in body and status not in {"pending", "done"}:
        return jsonify(error="status_invalid"), 400
    due_date = body.get("due_date")
    if "due_date" in body and due_date is not None and not _valid_iso_date(due_date):
        return jsonify(error="due_date_invalid"), 400
    updated = db_update_task(
        user_id,
        task_id,
        task_text.strip() if isinstance(task_text, str) else None,
        status,
        due_date,
        update_due_date="due_date" in body,
    )
    if not updated:
        return jsonify(error="task_not_found"), 404
    task = next((item for item in db_list_tasks(user_id) if item["id"] == task_id), None)
    if task is None:
        return jsonify(error="task_not_found"), 404
    return jsonify(task=task)


@api.delete("/tasks/<int:task_id>")
@_login_required
def remove_task(task_id: int):
    if not _csrf_valid():
        return jsonify(error="csrf_failed"), 403
    if not db_delete_task(int(_authenticated_user()["id"]), task_id):
        return jsonify(error="task_not_found"), 404
    return jsonify(deleted=True)


@api.get("/archive")
@_login_required
def archive():
    return jsonify(tasks=db_list_all_archive(int(_authenticated_user()["id"])))


@api.get("/stats")
@_login_required
def stats():
    return jsonify(stats=db_get_task_stats(int(_authenticated_user()["id"])))


@api.get("/stories")
@api.get("/notes")
@_login_required
def list_notes():
    requested_date = request.args.get("date")
    if requested_date is None:
        requested_date = datetime.now(ZoneInfo(TZ)).date().isoformat()
    if not _valid_iso_date(requested_date):
        return jsonify(
            error="date_invalid", message="Tanggal harus memakai format YYYY-MM-DD."
        ), 400
    notes = db_list_daily_notes(int(_authenticated_user()["id"]), requested_date)
    return jsonify(date=requested_date, stories=notes, notes=notes)


@api.post("/stories")
@api.post("/notes")
@_login_required
def create_note():
    if not _csrf_valid():
        return jsonify(error="csrf_failed"), 403
    body = _json_body()
    if body is None:
        return jsonify(error="json_required"), 400
    text = body.get("text")
    note_date = body.get("date") or datetime.now(ZoneInfo(TZ)).date().isoformat()
    if not isinstance(text, str) or not text.strip() or len(text.strip()) > 3000:
        return (
            jsonify(
                error="note_text_invalid",
                message="Teks story wajib diisi dan maksimal 3000 karakter.",
            ),
            400,
        )
    if not _valid_iso_date(note_date):
        return jsonify(
            error="date_invalid", message="Tanggal harus memakai format YYYY-MM-DD."
        ), 400
    user_id = int(_authenticated_user()["id"])
    note_id = db_add_daily_note(user_id, note_date, text.strip())
    note = next(
        (item for item in db_list_daily_notes(user_id, note_date) if item["id"] == note_id),
        None,
    )
    return jsonify(note=note, story=note), 201


@api.patch("/stories/<int:note_id>")
@api.patch("/notes/<int:note_id>")
@_login_required
def update_note(note_id: int):
    if not _csrf_valid():
        return jsonify(error="csrf_failed"), 403
    body = _json_body()
    text = body.get("text") if body else None
    if not isinstance(text, str) or not text.strip() or len(text.strip()) > 3000:
        return (
            jsonify(
                error="note_text_invalid",
                message="Teks story wajib diisi dan maksimal 3000 karakter.",
            ),
            400,
        )
    user_id = int(_authenticated_user()["id"])
    if not db_edit_daily_note(user_id, note_id, text.strip()):
        return jsonify(
            error="note_not_found", message="Story tidak ditemukan atau bukan milikmu."
        ), 404
    return jsonify(updated=True)


@api.delete("/stories/<int:note_id>")
@api.delete("/notes/<int:note_id>")
@_login_required
def remove_note(note_id: int):
    if not _csrf_valid():
        return jsonify(error="csrf_failed"), 403
    if not db_delete_daily_note(int(_authenticated_user()["id"]), note_id):
        return jsonify(
            error="note_not_found", message="Story tidak ditemukan atau bukan milikmu."
        ), 404
    return jsonify(deleted=True)
