"""Measure local command/database latency and report privacy-safe DB metadata."""

import asyncio
import json
import logging
import math
import statistics
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import DB_PATH  # noqa: E402
from database import (  # noqa: E402
    db_add_tasks,
    db_get_operational_metrics,
    db_get_task_stats,
    db_init_database,
    db_list_all_archive,
    db_list_pending_tasks,
    db_list_tasks,
)
from services.task_service import TaskService  # noqa: E402
from telegram_handlers.commands import CommandHandlers  # noqa: E402

BENCHMARK_USER_ID = 9_876_543_210
BENCHMARK_TASK_COUNT = 1000
BENCHMARK_ITERATIONS = 20


async def _empty_reply(*args, **kwargs):
    return None


def _percentile(samples: list[float], percentile: float) -> float:
    ordered = sorted(samples)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return ordered[index]


def _measure_database(db_path: Path) -> dict[str, dict[str, float]]:
    operations = {
        "list": lambda: db_list_tasks(BENCHMARK_USER_ID, db_path=db_path),
        "pending": lambda: db_list_pending_tasks(BENCHMARK_USER_ID, db_path=db_path),
        "archive": lambda: db_list_all_archive(BENCHMARK_USER_ID, db_path),
        "stats": lambda: db_get_task_stats(BENCHMARK_USER_ID, db_path),
    }
    results = {}
    for name, operation in operations.items():
        samples = []
        for _ in range(BENCHMARK_ITERATIONS):
            started = time.perf_counter()
            operation()
            samples.append((time.perf_counter() - started) * 1000)
        results[name] = {
            "p50_ms": round(statistics.median(samples), 3),
            "p95_ms": round(_percentile(samples, 0.95), 3),
        }
    return results


def _measure_handlers(db_path: Path) -> dict[str, dict[str, float]]:
    service = TaskService(db_path)
    handlers = CommandHandlers(service)
    loop = asyncio.new_event_loop()
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=BENCHMARK_USER_ID),
        message=SimpleNamespace(reply_text=_empty_reply),
    )
    commands = {
        "list": handlers.cmd_list,
        "pending": handlers.cmd_pending,
        "archive": handlers.cmd_archive,
        "stats": handlers.cmd_stats,
    }
    results = {}
    try:
        for name, callback in commands.items():
            samples = []
            for _ in range(BENCHMARK_ITERATIONS):
                started = time.perf_counter()
                loop.run_until_complete(callback(update, SimpleNamespace(args=[])))
                samples.append((time.perf_counter() - started) * 1000)
            results[name] = {
                "p50_ms": round(statistics.median(samples), 3),
                "p95_ms": round(_percentile(samples, 0.95), 3),
            }
    finally:
        loop.close()
    return results


def main() -> int:
    """Run an isolated synthetic benchmark; no Telegram/Groq calls are made."""
    logging.getLogger("latency").setLevel(logging.WARNING)
    with tempfile.TemporaryDirectory(prefix="todo-latency-") as directory:
        benchmark_db = Path(directory) / "benchmark.db"
        db_init_database(benchmark_db)
        db_add_tasks(
            BENCHMARK_USER_ID,
            [
                f"Synthetic task {index:04d} for benchmark only"
                for index in range(BENCHMARK_TASK_COUNT)
            ],
            db_path=benchmark_db,
        )
        report = {
            "benchmark": {
                "tasks": BENCHMARK_TASK_COUNT,
                "iterations_per_operation": BENCHMARK_ITERATIONS,
                "network_calls": 0,
                "database": _measure_database(benchmark_db),
                "handlers": _measure_handlers(benchmark_db),
            },
            "configured_database_metadata": db_get_operational_metrics(DB_PATH),
            "wsgi_workers": (
                __import__("os").environ.get("WEB_CONCURRENCY")
                or __import__("os").environ.get("WSGI_WORKERS")
                or "unknown outside the WSGI host"
            ),
            "pending_update_count": "available in webhook timing logs per WSGI process",
        }
        print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
