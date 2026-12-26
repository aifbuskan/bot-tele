"""Scheduled task gabungan: keep-alive dan arsip bulanan."""

# logging mencatat status keep-alive dan jumlah task yang diarsipkan.
import logging

# sys/Path memungkinkan script dijalankan dari direktori mana pun.
import sys
from pathlib import Path

# requests dipakai untuk satu pemanggilan healthz dengan timeout.
import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Konfigurasi BASE_URL dipakai untuk keep-alive; database mengarsipkan task lama.
from config import BASE_URL  # noqa: E402
from services.task_service import TaskService  # noqa: E402

LOGGER = logging.getLogger(__name__)


def main() -> int:
    """Panggil healthz lalu arsipkan task lama."""
    # Keep-alive dijalankan dulu agar web app dibangunkan.
    if BASE_URL:
        try:
            response = requests.get(f"{BASE_URL}/healthz", timeout=20)
            LOGGER.info("keep_alive status=%s", response.status_code)
        except requests.RequestException as exc:
            LOGGER.warning("keep_alive_failed error=%r", exc)
    # Arsip dijalankan meski request keep-alive gagal atau BASE_URL kosong.
    tasks = TaskService()
    backup = tasks.backup_database()
    LOGGER.info("database_backup file=%s size_bytes=%s", backup["file"], backup["size_bytes"])
    archived = tasks.archive_old_tasks()
    LOGGER.info("tasks_archived=%s", archived)
    pruned = tasks.prune_processed_updates()
    LOGGER.info("processed_updates_pruned=%s", pruned)
    return 0


if __name__ == "__main__":
    # Scheduled task selalu menghasilkan exit 0 bila operasi database berhasil.
    raise SystemExit(main())
