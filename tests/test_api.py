"""Tests for Telegram dashboard authentication and owner-scoped API access."""

import hashlib
import hmac
import time

import pytest

import api as dashboard_api
import database
from app import app


@pytest.fixture
def dashboard_client(tmp_path, monkeypatch):
    db_path = tmp_path / "dashboard.db"
    database.db_init_database(db_path)
    monkeypatch.setattr(dashboard_api, "BOT_TOKEN", "test-bot-token")
    monkeypatch.setattr(dashboard_api, "TELEGRAM_BOT_USERNAME", "test_todo_bot")
    monkeypatch.setattr(dashboard_api, "DASHBOARD_ORIGINS", ("http://localhost:5173",))
    monkeypatch.setattr(dashboard_api, "BASE_URL", "")
    monkeypatch.setattr(
        dashboard_api,
        "db_list_tasks",
        lambda user_id: database.db_list_tasks(user_id, db_path=db_path),
    )
    monkeypatch.setattr(
        dashboard_api,
        "db_add_tasks",
        lambda user_id, texts, due_date=None: database.db_add_tasks(
            user_id, texts, due_date, db_path
        ),
    )

    def update_task_for_user(
        user_id, task_id, task_text=None, status=None, due_date=None, update_due_date=False
    ):
        return database.db_update_task(
            user_id, task_id, task_text, status, due_date, update_due_date, db_path
        )

    monkeypatch.setattr(
        dashboard_api,
        "db_update_task",
        update_task_for_user,
    )
    monkeypatch.setattr(
        dashboard_api,
        "db_delete_task",
        lambda user_id, task_id: database.db_delete_task(user_id, task_id, db_path),
    )
    monkeypatch.setattr(
        dashboard_api,
        "db_list_all_archive",
        lambda user_id: database.db_list_all_archive(user_id, db_path),
    )
    monkeypatch.setattr(
        dashboard_api,
        "db_get_task_stats",
        lambda user_id: database.db_get_task_stats(user_id, db_path),
    )
    monkeypatch.setattr(
        dashboard_api,
        "db_list_daily_notes",
        lambda user_id, note_date: database.db_list_daily_notes(user_id, note_date, db_path),
    )
    monkeypatch.setattr(
        dashboard_api,
        "db_add_daily_note",
        lambda user_id, note_date, text: database.db_add_daily_note(
            user_id, note_date, text, db_path
        ),
    )
    monkeypatch.setattr(
        dashboard_api,
        "db_edit_daily_note",
        lambda user_id, note_id, text: database.db_edit_daily_note(user_id, note_id, text, db_path),
    )
    monkeypatch.setattr(
        dashboard_api,
        "db_delete_daily_note",
        lambda user_id, note_id: database.db_delete_daily_note(user_id, note_id, db_path),
    )
    app.config.update(TESTING=True, SECRET_KEY="test-session-secret")
    return app.test_client(), db_path


def signed_telegram_user(user_id=42, bot_token="test-bot-token", **extra):
    payload = {
        "id": user_id,
        "first_name": "Imron",
        "username": "imron_dev",
        "auth_date": int(time.time()),
        **extra,
    }
    data_check_string = "\n".join(f"{key}={payload[key]}" for key in sorted(payload))
    secret_key = hashlib.sha256(bot_token.encode()).digest()
    payload["hash"] = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    return payload


def login(client, user_id=42):
    response = client.post(
        "/api/auth/telegram",
        json=signed_telegram_user(user_id),
        headers={"Origin": "http://localhost:5173"},
    )
    assert response.status_code == 200
    return response.json["csrf_token"]


def test_telegram_login_verifies_hash_and_returns_session(dashboard_client):
    client, _ = dashboard_client

    response = client.post(
        "/api/auth/telegram",
        json=signed_telegram_user(),
        headers={"Origin": "http://localhost:5173"},
    )

    assert response.status_code == 200
    assert response.json["user"]["id"] == 42
    assert response.json["csrf_token"]
    assert response.json["timezone"] == dashboard_api.TZ
    current_user = client.get("/api/me").json
    assert current_user["authenticated"] is True
    assert current_user["timezone"] == dashboard_api.TZ


def test_unauthenticated_me_returns_server_timezone(dashboard_client):
    client, _ = dashboard_client

    response = client.get("/api/me")

    assert response.status_code == 200
    assert response.json["authenticated"] is False
    assert response.json["timezone"] == dashboard_api.TZ


def test_telegram_login_rejects_tampered_data_and_untrusted_origin(dashboard_client):
    client, _ = dashboard_client
    payload = signed_telegram_user()
    payload["first_name"] = "Changed"
    tampered = client.post(
        "/api/auth/telegram",
        json=payload,
        headers={"Origin": "http://localhost:5173"},
    )
    untrusted = client.post(
        "/api/auth/telegram",
        json=signed_telegram_user(),
        headers={"Origin": "https://attacker.example"},
    )

    assert tampered.status_code == 401
    assert untrusted.status_code == 403


def test_dashboard_api_sets_credentialed_cors_for_allowlisted_origin(dashboard_client, monkeypatch):
    client, _ = dashboard_client
    monkeypatch.setattr("app.dashboard_api_origins", lambda: {"https://dashboard.example"})

    response = client.options(
        "/api/auth/telegram",
        headers={
            "Origin": "https://dashboard.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == "https://dashboard.example"
    assert response.headers["Access-Control-Allow-Credentials"] == "true"


def test_task_api_requires_login_and_scopes_data_to_session_user(dashboard_client):
    client, db_path = dashboard_client
    database.db_add_task(42, "Task milikku", db_path)
    database.db_add_task(99, "Task orang lain", db_path)

    assert client.get("/api/tasks").status_code == 401
    csrf_token = login(client)
    response = client.get("/api/tasks")
    create_response = client.post(
        "/api/tasks",
        json={"tasks": ["Task baru", "Task kedua"], "due_date": "2026-12-10"},
        headers={"X-CSRF-Token": csrf_token, "Origin": "http://localhost:5173"},
    )

    assert [task["task_text"] for task in response.json["tasks"]] == ["Task milikku"]
    assert create_response.status_code == 201
    assert len(create_response.json["tasks"]) == 2
    assert all(task["due_date"] == "2026-12-10" for task in create_response.json["tasks"])
    assert len(database.db_list_tasks(99, db_path=db_path)) == 1


def test_task_mutations_require_csrf_and_cannot_access_another_users_task(dashboard_client):
    client, db_path = dashboard_client
    task_id = database.db_add_task(99, "Privat", db_path)
    csrf_token = login(client)

    missing_csrf = client.patch(f"/api/tasks/{task_id}", json={"status": "done"})
    foreign_task = client.patch(
        f"/api/tasks/{task_id}",
        json={"status": "done"},
        headers={"X-CSRF-Token": csrf_token, "Origin": "http://localhost:5173"},
    )

    assert missing_csrf.status_code == 403
    assert foreign_task.status_code == 404
    assert database.db_list_tasks(99, db_path=db_path)[0]["status"] == "pending"


def test_notes_crud_and_stats_are_owner_scoped(dashboard_client):
    client, db_path = dashboard_client
    note_id = database.db_add_daily_note(99, "2026-12-03", "Catatan privat", db_path)
    csrf_token = login(client)
    headers = {"X-CSRF-Token": csrf_token, "Origin": "http://localhost:5173"}

    notes = client.get("/api/notes?date=2026-12-03")
    stats = client.get("/api/stats")
    edit_foreign = client.patch(
        f"/api/notes/{note_id}", json={"text": "Bukan milikku"}, headers=headers
    )

    assert notes.status_code == 200 and notes.json["notes"] == []
    assert stats.json["stats"]["active_pending"] == 0
    assert edit_foreign.status_code == 404
    note = database.db_list_daily_notes(99, "2026-12-03", db_path)[0]
    assert note["note_text"] == "Catatan privat"


def test_story_api_aliases_keep_legacy_routes_and_owner_scope(dashboard_client):
    client, db_path = dashboard_client
    story_id = database.db_add_daily_note(42, "2026-12-03", "Story lama", db_path)
    database.db_add_daily_note(99, "2026-12-03", "Milik orang lain", db_path)
    csrf_token = login(client)
    headers = {"X-CSRF-Token": csrf_token, "Origin": "http://localhost:5173"}

    stories = client.get("/api/stories?date=2026-12-03")
    legacy_notes = client.get("/api/notes?date=2026-12-03")
    created = client.post(
        "/api/stories",
        json={"text": "Story baru", "date": "2026-12-03"},
        headers=headers,
    )
    updated = client.patch(
        f"/api/stories/{story_id}",
        json={"text": "Story diperbarui"},
        headers=headers,
    )
    removed = client.delete(f"/api/stories/{created.json['story']['id']}", headers=headers)

    assert stories.json["stories"] == legacy_notes.json["notes"]
    assert [row["note_text"] for row in stories.json["stories"]] == ["Story lama"]
    assert created.status_code == 201
    assert created.json["story"]["note_text"] == "Story baru"
    assert updated.status_code == 200
    assert removed.status_code == 200
    assert client.get("/api/notes?date=2026-12-03").json["notes"][0]["note_text"] == (
        "Story diperbarui"
    )


def test_story_api_rejects_invalid_date_with_helpful_message(dashboard_client):
    client, _ = dashboard_client
    login(client)

    response = client.get("/api/stories?date=2026-02-30")

    assert response.status_code == 400
    assert response.json["message"] == "Tanggal harus memakai format YYYY-MM-DD."
