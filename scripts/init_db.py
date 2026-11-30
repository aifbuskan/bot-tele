"""Inisialisasi database SQLite."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database import db_init_database  # noqa: E402


def main() -> int:
    """Inisialisasi database dan kembalikan exit code."""
    db_init_database()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
