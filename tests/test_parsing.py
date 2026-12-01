"""Unit test parsing command."""

# pytest menyediakan parametrized test untuk berbagai input invalid.
import pytest

# Parser diuji terpisah dari Telegram API agar tidak ada panggilan jaringan.
from bot_handlers import format_task_date, parse_archive_month, parse_task_id


# Semua nilai ini tidak boleh diubah menjadi ID numerik.
@pytest.mark.parametrize("value", ["", "abc", "12x", "-1"])
def test_task_id_rejects_invalid(value):
    assert parse_task_id(value) is None


def test_task_id_accepts_number():
    # Spasi dihapus sebelum konversi dan ID dikembalikan sebagai integer.
    assert parse_task_id(" 42 ") == 42


def test_task_date_formats_day_month_and_year():
    assert format_task_date("2026-12-01 09:30:00") == "01-12-2026"


def test_archive_month_parser():
    # Format lengkap diterima; argumen kosong memakai default bulan lalu.
    assert parse_archive_month("2026-10") == "2026-10"
    assert parse_archive_month("") is None


# Input berformat salah atau rentang bulan invalid harus ditolak.
@pytest.mark.parametrize("value", ["2026-13", "202610", "xx-xx"])
def test_archive_month_rejects_invalid(value):
    with pytest.raises(ValueError):
        parse_archive_month(value)
