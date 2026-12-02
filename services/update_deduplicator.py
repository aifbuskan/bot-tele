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
            expired = [
                key for key, seen_at in self._seen.items() if now - seen_at >= self.ttl_seconds
            ]
            for key in expired:
                del self._seen[key]
            if update_id in self._seen:
                return False
            self._seen[update_id] = now
            return True

    def forget(self, update_id: int) -> None:
        """Remove an update after processing failure so Telegram can retry it."""
        with self._lock:
            self._seen.pop(update_id, None)
