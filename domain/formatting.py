"""Presentation formatting helpers independent of Telegram."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from config import TZ

ARCHIVE_MONTH_LABELS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Mei",
    "Jun",
    "Jul",
    "Agu",
    "Sep",
    "Okt",
    "Nov",
    "Des",
)

ARCHIVE_MONTH_NAMES = (
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)


def format_task_date(created_at: str) -> str:
    """Format a SQLite timestamp as DD-MM-YYYY."""
    year, month, day = created_at[:10].split("-")
    return f"{day}-{month}-{year}"


def format_task_done_at(done_at: str | None) -> str:
    """Format a stored UTC completion timestamp in the configured timezone."""
    if not done_at:
        return "tanggal tidak tercatat"
    timestamp = datetime.fromisoformat(done_at.replace("Z", "+00:00"))
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    local_timestamp = timestamp.astimezone(ZoneInfo(TZ))
    return local_timestamp.strftime("%d-%m-%Y %H:%M")
