"""Hapus webhook Telegram secara manual."""

import asyncio
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from telegram import Bot  # noqa: E402

from config import BOT_TOKEN  # noqa: E402

LOGGER = logging.getLogger(__name__)


async def main() -> int:
    """Hapus webhook Telegram."""
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN belum dikonfigurasi")
    await Bot(BOT_TOKEN).delete_webhook()
    LOGGER.info("webhook_deleted")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
