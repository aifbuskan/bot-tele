"""Scheduled task gabungan: keep-alive dan arsip bulanan."""

import logging
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import BASE_URL  # noqa: E402
from database import db_archive_old_tasks  # noqa: E402

LOGGER = logging.getLogger(__name__)


def main() -> int:
    """Panggil healthz lalu arsipkan task lama."""
    if BASE_URL:
        try:
            response = requests.get(f"{BASE_URL}/healthz", timeout=20)
            LOGGER.info("keep_alive status=%s", response.status_code)
        except requests.RequestException as exc:
            LOGGER.warning("keep_alive_failed error=%r", exc)
    archived = db_archive_old_tasks()
    LOGGER.info("tasks_archived=%s", archived)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
