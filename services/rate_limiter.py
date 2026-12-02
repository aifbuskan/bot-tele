"""Small in-memory sliding-window rate limiter."""

from collections import defaultdict
from time import monotonic


class InMemoryRateLimiter:
    """Track request timestamps per user in one process."""

    def __init__(self) -> None:
        self._timestamps: defaultdict[int, list[float]] = defaultdict(list)

    def allow(self, user_id: int, limit: int, window_seconds: float = 60) -> bool:
        """Return whether one request is allowed for this user."""
        now = monotonic()
        timestamps = [value for value in self._timestamps[user_id] if now - value < window_seconds]
        if len(timestamps) >= limit:
            self._timestamps[user_id] = timestamps
            return False
        timestamps.append(now)
        self._timestamps[user_id] = timestamps
        return True

    def clear(self, user_id: int) -> None:
        """Clear one user's limit, primarily for tests."""
        self._timestamps.pop(user_id, None)
