"""Unit test parsing command."""

import pytest

from bot_handlers import parse_archive_month, parse_task_id


@pytest.mark.parametrize("value", ["", "abc", "12x", "-1"])
def test_task_id_rejects_invalid(value):
    assert parse_task_id(value) is None


def test_task_id_accepts_number():
    assert parse_task_id(" 42 ") == 42


def test_archive_month_parser():
    assert parse_archive_month("2026-10") == "2026-10"
    assert parse_archive_month("") is None


@pytest.mark.parametrize("value", ["2026-13", "202610", "xx-xx"])
def test_archive_month_rejects_invalid(value):
    with pytest.raises(ValueError):
        parse_archive_month(value)
