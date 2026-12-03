"""One-time migration to reset active task IDs for the current month."""

import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database import db_migrate_monthly_task_ids  # noqa: E402

LOGGER = logging.getLogger(__name__)


def main() -> int:
    """Run the monthly task-ID migration and report its counts."""
    result = db_migrate_monthly_task_ids()
    LOGGER.info(
        "monthly_task_id_migration archived=%s renumbered=%s",
        result["archived"],
        result["renumbered"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
