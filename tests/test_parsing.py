"""Unit test parsing command."""

from datetime import date

# pytest menyediakan parametrized test untuk berbagai input invalid.
import pytest

# Parser diuji terpisah dari Telegram API agar tidak ada panggilan jaringan.
from domain.formatting import (
    format_task_date,
    format_task_day,
    format_task_done_at,
    format_task_month,
    task_date_key,
)
from domain.parsing import (
    parse_archive_period,
    parse_recap_month,
    parse_story_command,
    parse_task_id,
)


# Semua nilai ini tidak boleh diubah menjadi ID numerik.
@pytest.mark.parametrize("value", ["", "abc", "12x", "-1"])
def test_task_id_rejects_invalid(value):
    assert parse_task_id(value) is None


def test_task_id_accepts_number():
    # Spasi dihapus sebelum konversi dan ID dikembalikan sebagai integer.
    assert parse_task_id(" 42 ") == 42


def test_recap_period_defaults_to_current_month_and_accepts_year_or_month():
    current_date = date(2026, 12, 27)
    assert parse_recap_month([], current_date) == "2026-12"
    assert parse_recap_month(["2026"], current_date) == "2026"
    assert parse_recap_month(["2026-03"], current_date) == "2026-03"
    assert parse_recap_month(["Mar"], current_date) == "2026-03"
    assert parse_recap_month(["Maret"], current_date) == "2026-03"


@pytest.mark.parametrize(
    "args",
    [["2026-13"], ["2026-02-01"], ["2027-01"], ["2027"], ["2026-03", "extra"]],
)
def test_recap_month_rejects_invalid_or_future_month(args):
    with pytest.raises(ValueError):
        parse_recap_month(args, date(2026, 12, 27))


def test_story_parser_reads_today_when_empty_and_parses_text():
    assert parse_story_command([]).action == "read_today"
    command = parse_story_command(["Hari", "yang", "baik"])
    assert (command.action, command.text) == ("add", "Hari yang baik")


def test_story_parser_accepts_ai_summary_without_date_and_with_valid_date():
    assert parse_story_command(["ai"]).action == "summarize"
    command = parse_story_command(["ai", "2026-12-03"])
    assert command.action == "summarize"
    assert command.story_date.isoformat() == "2026-12-03"


def test_story_parser_rejects_invalid_ai_summary_arguments():
    with pytest.raises(ValueError, match="Tanggal tidak valid"):
        parse_story_command(["ai", "2026-02-30"])
    with pytest.raises(ValueError, match="Gunakan: /story ai"):
        parse_story_command(["ai", "2026-12-03", "extra"])


def test_story_parser_accepts_standalone_month_name_for_default_year():
    command = parse_story_command(["Mar"], default_year=2026)
    assert command.action == "read_month"
    assert command.story_period == "2026-03"
    ai_command = parse_story_command(["ai", "Maret"], default_year=2026)
    assert ai_command.action == "summarize"
    assert ai_command.story_period == "2026-03"


def test_story_parser_reads_year_and_month_periods():
    assert parse_story_command(["2026"]).action == "read_year"
    assert parse_story_command(["2026"]).story_period == "2026"
    assert parse_story_command(["2026-03"]).action == "read_month"
    assert parse_story_command(["2026-03"]).story_period == "2026-03"
    assert parse_story_command(["xyz"]).action == "add"


def test_story_parser_reads_valid_date_and_rejects_invalid_date():
    command = parse_story_command(["2026-12-03"])
    assert command.action == "read_date"
    assert command.story_date.isoformat() == "2026-12-03"
    with pytest.raises(ValueError, match="Tanggal tidak valid"):
        parse_story_command(["2026-02-30"])


@pytest.mark.parametrize(
    ("args", "action", "story_id", "text"),
    [
        (["edit", "12", "Momen", "baru"], "edit", 12, "Momen baru"),
        (["delete", "12"], "delete", 12, ""),
    ],
)
def test_story_parser_edits_and_deletes(args, action, story_id, text):
    command = parse_story_command(args)
    assert (command.action, command.story_id, command.text) == (action, story_id, text)


@pytest.mark.parametrize("args", [["edit", "abc", "teks"], ["delete", "abc"]])
def test_story_parser_rejects_invalid_ids(args):
    with pytest.raises(ValueError, match="ID story harus berupa angka"):
        parse_story_command(args)


def test_story_parser_rejects_empty_and_overlong_edits():
    with pytest.raises(ValueError, match="Gunakan: /story edit"):
        parse_story_command(["edit", "2"])
    with pytest.raises(ValueError, match="maksimal 3000"):
        parse_story_command(["edit", "2", "x" * 3001])


def test_task_date_formats_day_month_and_year():
    assert format_task_date("2026-12-01 09:30:00") == "01-12-2026"


def test_task_done_at_formats_utc_timestamp_in_configured_timezone(monkeypatch):
    monkeypatch.setattr("domain.formatting.TZ", "Asia/Jakarta")

    assert format_task_done_at("2026-12-01 20:00:00") == "02-12-2026 03:00"
    assert format_task_done_at(None) == "tanggal tidak tercatat"
    assert task_date_key("2026-12-31 18:00:00") == "2027-01-01"
    assert format_task_month("2027-01-01") == "Januari 2027"
    assert format_task_day("2027-01-01") == "01 Jan"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", (2026, None)),
        ("2026", (2026, None)),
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
