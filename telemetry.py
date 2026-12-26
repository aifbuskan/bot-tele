"""Safe per-update timing context for logs."""

import logging
from contextvars import ContextVar
from typing import Any

LOGGER = logging.getLogger("latency")

update_id_context: ContextVar[int | None] = ContextVar("update_id", default=None)
user_id_context: ContextVar[int | None] = ContextVar("user_id", default=None)
command_context: ContextVar[str | None] = ContextVar("command", default=None)


def log_timing(event: str, duration_ms: float | None = None, **fields: Any) -> None:
    """Write structured timing metadata without request content."""
    data: dict[str, Any] = {
        "event": event,
        "update_id": update_id_context.get(),
        "user_id": user_id_context.get(),
        "command": command_context.get(),
    }
    if duration_ms is not None:
        data["duration_ms"] = round(duration_ms, 3)
    data.update(fields)
    LOGGER.info(" ".join(f"{key}={value}" for key, value in data.items()))
