"""Pure parsing helpers for command arguments."""

import re
from dataclasses import dataclass
from datetime import date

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


@dataclass(frozen=True)
class StoryCommand:
    """Parsed action and payload for a /story command."""

    action: str
    story_id: int | None = None
    story_date: date | None = None
    story_period: str | None = None
    text: str = ""


def parse_task_id(text: str) -> int | None:
    """Parse exactly one numeric task ID."""
    text = text.strip()
    return int(text) if text.isdigit() else None


def parse_recap_month(args: list[str], today: date) -> str:
    """Parse an optional year/month recap period, defaulting to the current month."""
    if not args:
        return today.strftime("%Y-%m")
    if len(args) != 1:
        raise ValueError("Gunakan /recap [YYYY] atau /recap [YYYY-MM].")

    value = args[0].strip()
    if re.fullmatch(r"\d{4}", value):
        year = int(value)
        if not 1 <= year <= 9999:
            raise ValueError("Tahun tidak valid.")
        if year > today.year:
            raise ValueError("Rekap tahun mendatang belum tersedia.")
        return value

    if re.fullmatch(r"\d{4}-\d{2}", value):
        try:
            requested = date.fromisoformat(f"{value}-01")
        except ValueError as exc:
            raise ValueError("Bulan tidak valid. Gunakan format YYYY-MM.") from exc
        if requested > today.replace(day=1):
            raise ValueError("Rekap bulan mendatang belum tersedia.")
        return requested.strftime("%Y-%m")

    normalized = value.lower().replace(".", "")
    month = ARCHIVE_MONTHS.get(normalized)
    if month is not None:
        requested = date(today.year, month, 1)
        if requested > today.replace(day=1):
            raise ValueError("Rekap bulan mendatang belum tersedia.")
        return requested.strftime("%Y-%m")

    if value.isdigit():
        month = int(value)
        if 1 <= month <= 12:
            requested = date(today.year, month, 1)
            if requested > today.replace(day=1):
                raise ValueError("Rekap bulan mendatang belum tersedia.")
            return requested.strftime("%Y-%m")

    raise ValueError("Gunakan /recap [YYYY], /recap [YYYY-MM], atau nama/nomor bulan.")


def parse_story_command(args: list[str], default_year: int | None = None) -> StoryCommand:
    """Parse /story arguments without Telegram or database dependencies."""
    default_year = default_year or date.today().year
    text = " ".join(args).strip()
    if not text:
        return StoryCommand("read_today")

    parts = text.split(maxsplit=2)
    action = parts[0].lower()
    if action == "ai":
        if len(parts) == 1:
            return StoryCommand("summarize")
        if len(parts) != 2:
            raise ValueError("Gunakan: /story ai [YYYY | YYYY-MM | YYYY-MM-DD]")
        period = parts[1]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", period):
            try:
                story_date = date.fromisoformat(period)
            except ValueError as exc:
                raise ValueError("Tanggal tidak valid. Gunakan format YYYY-MM-DD.") from exc
            return StoryCommand("summarize", story_date=story_date)
        if re.fullmatch(r"\d{4}-\d{2}", period):
            try:
                date.fromisoformat(f"{period}-01")
            except ValueError as exc:
                raise ValueError("Bulan tidak valid. Gunakan format YYYY-MM.") from exc
            return StoryCommand("summarize", story_period=period)
        if re.fullmatch(r"\d{4}", period):
            year = int(period)
            if not 1 <= year <= 9999:
                raise ValueError("Tahun tidak valid.")
            return StoryCommand("summarize", story_period=period)
        month = ARCHIVE_MONTHS.get(period.lower().replace(".", ""))
        if month is not None:
            return StoryCommand("summarize", story_period=f"{default_year:04d}-{month:02d}")
        raise ValueError("Gunakan: /story ai [YYYY | YYYY-MM | YYYY-MM-DD | nama bulan]")

    if action in {"edit", "delete"}:
        if len(parts) < 2:
            raise ValueError(f"Gunakan: /story {action} <id>")
        story_id = parse_task_id(parts[1])
        if story_id is None:
            raise ValueError("ID story harus berupa angka.")
        if action == "delete":
            if len(parts) != 2:
                raise ValueError("Gunakan: /story delete <id>")
            return StoryCommand("delete", story_id=story_id)
        if len(parts) != 3 or not parts[2].strip():
            raise ValueError("Gunakan: /story edit <id> <teks baru>")
        story_text = parts[2].strip()
        if len(story_text) > 3000:
            raise ValueError("Story maksimal 3000 karakter.")
        return StoryCommand("edit", story_id=story_id, text=story_text)

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            story_date = date.fromisoformat(text)
        except ValueError as exc:
            raise ValueError("Tanggal tidak valid. Gunakan format YYYY-MM-DD.") from exc
        return StoryCommand("read_date", story_date=story_date)

    if re.fullmatch(r"\d{4}-\d{2}", text):
        try:
            date.fromisoformat(f"{text}-01")
        except ValueError as exc:
            raise ValueError("Bulan tidak valid. Gunakan format YYYY-MM.") from exc
        return StoryCommand("read_month", story_period=text)

    if re.fullmatch(r"\d{4}", text):
        year = int(text)
        if not 1 <= year <= 9999:
            raise ValueError("Tahun tidak valid.")
        return StoryCommand("read_year", story_period=text)

    normalized_text = text.lower().replace(".", "")
    month = ARCHIVE_MONTHS.get(normalized_text)
    if month is not None:
        return StoryCommand("read_month", story_period=f"{default_year:04d}-{month:02d}")

    if not text:
        raise ValueError("Teks story tidak boleh kosong.")
    if len(text) > 3000:
        raise ValueError("Story maksimal 3000 karakter.")
    return StoryCommand("add", text=text)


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
            raise ValueError("Bulan harus antara 1 dan 12")
        if part in ARCHIVE_MONTHS:
            return default_year, ARCHIVE_MONTHS[part]
        raise ValueError("Gunakan /archive [tahun] [nomor/nama bulan]")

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
