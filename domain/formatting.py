"""Presentation formatting helpers independent of Telegram."""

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


def format_task_date(created_at: str) -> str:
    """Format a SQLite timestamp as DD-MM-YYYY."""
    year, month, day = created_at[:10].split("-")
    return f"{day}-{month}-{year}"
