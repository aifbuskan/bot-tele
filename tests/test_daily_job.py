"""Scheduled task runs keep-alive, backup, archive, and ledger pruning."""

from types import SimpleNamespace

from scripts import daily_job


def test_daily_job_archives_and_prunes_after_keep_alive(monkeypatch):
    calls = []

    class FakeTaskService:
        def backup_database(self):
            calls.append("backup")
            return {"file": "todo.db.backup", "size_bytes": 2048}

        def archive_old_tasks(self):
            calls.append("archive")
            return 3

        def prune_processed_updates(self):
            calls.append("prune")
            return 7

    monkeypatch.setattr(daily_job, "BASE_URL", "https://example.test")
    monkeypatch.setattr(daily_job, "TaskService", FakeTaskService)
    monkeypatch.setattr(
        daily_job.requests,
        "get",
        lambda url, timeout: (
            calls.append(("healthz", url, timeout)) or SimpleNamespace(status_code=200)
        ),
    )

    assert daily_job.main() == 0
    assert calls == [
        ("healthz", "https://example.test/healthz", 20),
        "backup",
        "archive",
        "prune",
    ]
