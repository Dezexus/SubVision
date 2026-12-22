"""Hourly cleanup of the storage, run by the API."""

import asyncio
import logging

import redis.asyncio as aioredis

from subvision.core.config import settings
from subvision.core.jobs import pending_jobs_key
from subvision.core.storage import storage_manager

logger = logging.getLogger(__name__)

_DAY_SEC = 86400
_INTERVAL_SEC = 3600


async def remove_expired_files(redis_conn: aioredis.Redis) -> list[str]:
    """Delete uploads and renders unused for FILE_RETENTION_DAYS, sparing files of queued or running jobs."""
    if settings.file_retention_days <= 0:
        return []
    removed = []
    for name in await asyncio.to_thread(storage_manager.list_expired, settings.file_retention_days * _DAY_SEC):
        if await redis_conn.exists(pending_jobs_key(name)):
            continue
        if await storage_manager.delete_file(name):
            removed.append(name)
    if removed:
        logger.info("Retention removed %d file(s): %s", len(removed), ", ".join(removed))
    return removed


async def cleanup_loop(redis_conn: aioredis.Redis) -> None:
    """Remove stale partial uploads and stored files past their retention."""
    while True:
        try:
            await asyncio.to_thread(storage_manager.remove_stale_temp, _DAY_SEC)
            await remove_expired_files(redis_conn)
        except Exception as e:
            logger.error("Cleanup loop error: %s", e)
        await asyncio.sleep(_INTERVAL_SEC)
