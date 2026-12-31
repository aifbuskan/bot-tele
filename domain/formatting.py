"""Presentation formatting helpers independent of Telegram."""

from datetime import date, datetime, timezone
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
    """Format a task timestamp or date as DD-MM-YYYY in the configured timezone."""
    year, month, day = task_date_key(created_at).split("-")
    return f"{day}-{month}-{year}"


def task_date_key(value: str) -> str:
    """Return a timestamp's calendar date in the configured timezone."""
    if len(value) == 10:
        return date.fromisoformat(value).isoformat()
    return _local_timestamp(value).date().isoformat()


def format_task_month(date_key: str) -> str:
    """Format a YYYY-MM-DD key as an Indonesian month and year."""
    year, month, _ = date_key.split("-")
    return f"{ARCHIVE_MONTH_NAMES[int(month) - 1]} {year}"


def format_task_day(date_key: str) -> str:
    """Format a YYYY-MM-DD key as a compact day and month."""
    _, month, day = date_key.split("-")
    return f"{day} {ARCHIVE_MONTH_LABELS[int(month) - 1]}"


def format_task_time(timestamp: str | None) -> str:
    """Format a stored UTC timestamp as local HH:MM."""
    if not timestamp:
        return "waktu tidak tercatat"
    return _local_timestamp(timestamp).strftime("%H:%M")


def format_task_done_at(done_at: str | None) -> str:
    """Format a stored UTC completion timestamp in the configured timezone."""
    if not done_at:
        return "tanggal tidak tercatat"
    timestamp = _local_timestamp(done_at)
    return timestamp.strftime("%d-%m-%Y %H:%M")


def _local_timestamp(value: str) -> datetime:
    """Parse a stored timestamp as UTC and convert it to the configured timezone."""
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(ZoneInfo(TZ))
