"""Unit test parsing command."""

# pytest menyediakan parametrized test untuk berbagai input invalid.
import pytest

# Parser diuji terpisah dari Telegram API agar tidak ada panggilan jaringan.
from domain.formatting import format_task_date
from domain.parsing import parse_archive_period, parse_task_id


# Semua nilai ini tidak boleh diubah menjadi ID numerik.
@pytest.mark.parametrize("value", ["", "abc", "12x", "-1"])
def test_task_id_rejects_invalid(value):
    assert parse_task_id(value) is None


def test_task_id_accepts_number():
    # Spasi dihapus sebelum konversi dan ID dikembalikan sebagai integer.
    assert parse_task_id(" 42 ") == 42


def test_task_date_formats_day_month_and_year():
    assert format_task_date("2026-12-01 09:30:00") == "01-12-2026"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", (2026, None)),
        ("3", (2026, 3)),
        ("Mar", (2026, 3)),
        ("Maret", (2026, 3)),
        ("2025 10", (2025, 10)),
        ("2025 Okt", (2025, 10)),
        ("2025-09", (2025, 9)),
    ],
)
def test_archive_period_parser(text, expected):
    assert parse_archive_period(text, 2026) == expected


# Input berformat salah atau rentang bulan invalid harus ditolak.
@pytest.mark.parametrize("value", ["2026-13", "13", "2025 0", "2025 xyz", "xx-xx"])
def test_archive_period_rejects_invalid(value):
    with pytest.raises(ValueError):
        parse_archive_period(value, 2026)
