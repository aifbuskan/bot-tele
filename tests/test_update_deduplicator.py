"""Unit tests for Telegram update retry deduplication."""

from services.update_deduplicator import UpdateDeduplicator


def test_repeated_update_is_rejected():
    deduplicator = UpdateDeduplicator()

    assert deduplicator.mark_seen(12345)
    assert not deduplicator.mark_seen(12345)


def test_different_updates_are_accepted():
    deduplicator = UpdateDeduplicator()

    assert deduplicator.mark_seen(12345)
    assert deduplicator.mark_seen(12346)
