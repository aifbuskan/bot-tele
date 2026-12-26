"""Thread-safe, in-memory deduplicator for retried Telegram updates."""

import threading
import time


class UpdateDeduplicator:
    """Remember update IDs for a bounded time in one process."""

    def __init__(self, ttl_seconds: float = 600) -> None:
        self.ttl_seconds = ttl_seconds
        self._seen: dict[int, float] = {}
        self._lock = threading.Lock()

    def mark_seen(self, update_id: int) -> bool:
        """Return True for a new update, False for a retry."""
        now = time.monotonic()
        with self._lock:
            for _ in range(64):
                oldest_id = next(iter(self._seen), None)
                if oldest_id is None or now - self._seen[oldest_id] < self.ttl_seconds:
                    break
                del self._seen[oldest_id]

            seen_at = self._seen.get(update_id)
            if seen_at is not None and now - seen_at < self.ttl_seconds:
                return False
            if seen_at is not None:
                del self._seen[update_id]
            self._seen[update_id] = now
            return True

    def forget(self, update_id: int) -> None:
        """Remove an update after processing failure so Telegram can retry it."""
        with self._lock:
            self._seen.pop(update_id, None)
