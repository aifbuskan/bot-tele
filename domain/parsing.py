"""Pure parsing helpers for command arguments."""

import re

ARCHIVE_MONTHS = {
    "jan": 1,
    "januari": 1,
    "january": 1,
    "feb": 2,
    "februari": 2,
    "february": 2,
    "mar": 3,
    "maret": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "mei": 5,
    "may": 5,
    "jun": 6,
    "juni": 6,
    "june": 6,
    "jul": 7,
    "juli": 7,
    "july": 7,
    "agu": 8,
    "agt": 8,
    "agustus": 8,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "okt": 10,
    "oct": 10,
    "oktober": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "des": 12,
    "dec": 12,
    "desember": 12,
    "december": 12,
}


def parse_task_id(text: str) -> int | None:
    """Parse exactly one numeric task ID."""
    text = text.strip()
    return int(text) if text.isdigit() else None


def parse_archive_period(text: str, default_year: int) -> tuple[int, int | None]:
    """Parse an archive year and optional month."""
    parts = text.strip().lower().replace(".", "").split()
    if not parts:
        return default_year, None

    if len(parts) == 1 and re.fullmatch(r"\d{4}-\d{1,2}", parts[0]):
        year_text, month_text = parts[0].split("-")
        year, month = int(year_text), int(month_text)
        if not 1 <= month <= 12:
            raise ValueError("Bulan harus antara 1 dan 12")
        return year, month

    if len(parts) == 1:
        part = parts[0]
        if part.isdigit():
            value = int(part)
            if len(part) == 4 and 1 <= value <= 9999:
                return value, None
            if 1 <= value <= 12:
                return default_year, value
            raise ValueError("Bulan harus antara 1 dan 12, atau masukkan tahun 4 digit")
        month = ARCHIVE_MONTHS.get(part)
        if month is None:
            raise ValueError("Gunakan /archive [tahun] [nomor/nama bulan]")
        return default_year, month

    if len(parts) == 2 and parts[0].isdigit():
        year = int(parts[0])
        if not 1 <= year <= 9999:
            raise ValueError("Tahun tidak valid")
        month_text = parts[1]
        if month_text.isdigit():
            month = int(month_text)
            if not 1 <= month <= 12:
                raise ValueError("Bulan harus antara 1 dan 12")
        else:
            month = ARCHIVE_MONTHS.get(month_text)
            if month is None:
                raise ValueError("Nama bulan tidak dikenali")
        return year, month

    raise ValueError("Gunakan /archive [tahun] [nomor/nama bulan]")
