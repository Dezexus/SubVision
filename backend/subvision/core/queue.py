"""The job queue: one Redis list, read by one worker that runs one job at a time.

A job moves from ``jobs:queue`` to ``jobs:running`` in one step, so a worker that dies leaves
it there for the next start to report. Jobs are never run twice: one that killed the worker
would kill it again.
"""

import json
import sys
from typing import Any, NamedTuple, Optional

import redis
import redis.asyncio as aioredis

from subvision.core.config import settings

QUEUE_KEY = "jobs:queue"
RUNNING_KEY = "jobs:running"
WORKER_ALIVE_KEY = "worker:alive"
WORKER_ALIVE_TTL_SEC = 60


class QueuedJob(NamedTuple):
    job_id: str
    task: str
    config: dict[str, Any]
    # The exact list item, needed to remove it.
    raw: bytes


def _parse(raw: bytes) -> QueuedJob:
    data = json.loads(raw)
    return QueuedJob(data["job_id"], data["task"], data["config"], raw)


async def enqueue_job(redis_conn: aioredis.Redis, task: str, job_id: str, config: dict[str, Any]) -> None:
    await redis_conn.lpush(QUEUE_KEY, json.dumps({"job_id": job_id, "task": task, "config": config}))


async def take_job(redis_conn: aioredis.Redis, timeout: float) -> Optional[QueuedJob]:
    """Oldest queued job, now marked as running, or None if none came within ``timeout`` seconds."""
    raw = await redis_conn.blmove(QUEUE_KEY, RUNNING_KEY, timeout, "RIGHT", "LEFT")
    return _parse(raw) if raw else None


async def finish_job(redis_conn: aioredis.Redis, job: QueuedJob) -> None:
    await redis_conn.lrem(RUNNING_KEY, 0, job.raw)


async def interrupted_jobs(redis_conn: aioredis.Redis) -> list[QueuedJob]:
    """Jobs a previous worker took and never finished. Only valid before this worker takes one."""
    return [_parse(raw) for raw in await redis_conn.lrange(RUNNING_KEY, 0, -1)]


async def report_alive(redis_conn: aioredis.Redis) -> None:
    await redis_conn.setex(WORKER_ALIVE_KEY, WORKER_ALIVE_TTL_SEC, "1")


if __name__ == "__main__":
    # The worker container's healthcheck.
    sys.exit(0 if redis.Redis.from_url(settings.redis_url).exists(WORKER_ALIVE_KEY) else 1)
