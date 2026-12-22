import asyncio
import logging
import json
import signal
import time
import os
from typing import Any, Awaitable, Callable, Dict
import redis.asyncio as aioredis
import redis
import numpy as np

from subvision.core.config import settings
from subvision.core.logging_config import setup_logging
from subvision.core.storage import storage_manager
from subvision.core.exceptions import TaskCancelledError
from subvision.core.jobs import (
    JOB_META_TTL_SEC,
    clear_active_job_if_match,
    extend_active_job,
)
from subvision.core.queue import (
    WORKER_ALIVE_TTL_SEC,
    QueuedJob,
    finish_job,
    interrupted_jobs,
    report_alive,
    take_job,
)
from subvision.processing.pipeline import run_ocr_pipeline
from subvision.processing.region_finder import run_region_finder
from subvision.processing.ocr_engine import get_paddle_engine
from subvision.rendering.pipeline import render_blur_pipeline
from subvision.rendering.models import RenderTaskConfig

setup_logging(settings.log_level)

_sync_redis_client = None


def get_sync_redis() -> redis.Redis:
    """Retrieve or initialize synchronous Redis client singleton."""
    global _sync_redis_client
    if _sync_redis_client is None:
        _sync_redis_client = redis.Redis.from_url(settings.redis_url)
    return _sync_redis_client


class RedisEventBus:
    """Implementation of the EventBus using Redis Pub/Sub and State Storage."""

    def __init__(self, redis_conn: aioredis.Redis, client_id: str, job_id: str, loop: asyncio.AbstractEventLoop):
        self._redis = redis_conn
        self._client_id = client_id
        self._job_id = job_id
        self._loop = loop
        # Events are sent one at a time, in the order they were queued.
        self._lock = asyncio.Lock()
        self._finished = False

    async def publish_async(self, payload: Dict[str, Any]) -> None:
        """Send an event and store it for reconnecting clients. Nothing follows a finish event."""
        payload["job_id"] = self._job_id
        async with self._lock:
            if self._finished:
                return
            try:
                payload_str = json.dumps(payload, default=str)
                msg_type = payload.get("type")
                self._finished = msg_type == "finish"
                pipe = self._redis.pipeline()
                if msg_type in ("progress", "finish"):
                    pipe.setex(f"job_status:{self._job_id}", JOB_META_TTL_SEC, payload_str)
                if msg_type == "progress":
                    extend_active_job(pipe, self._client_id, self._job_id)
                elif msg_type == "finish":
                    pipe.setex(f"client_last_state:{self._client_id}", JOB_META_TTL_SEC, payload_str)
                pipe.publish(f"ws_{self._client_id}", payload_str)
                await pipe.execute()
            except Exception as e:
                logging.error(f"EventBus publish failed: {e}")

    def publish_sync(self, payload: Dict[str, Any]) -> None:
        if not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(self.publish_async(payload), self._loop)


class RedisCancellationToken:
    """Token to verify user cancellation via Redis."""

    def __init__(self, job_id: str) -> None:
        self._job_id = job_id
        self._sync_redis = get_sync_redis()
        self._last_check = 0.0
        self._cached_result = False

    async def is_cancelled(self) -> bool:
        return self.is_cancelled_sync()

    def is_cancelled_sync(self) -> bool:
        now = time.time()
        if now - self._last_check > 1.0:
            try:
                self._cached_result = bool(self._sync_redis.exists(f"job:{self._job_id}:cancel"))
            except Exception as e:
                logging.error(f"Sync cancel check failed for {self._job_id}: {e}")
                self._cached_result = False
            self._last_check = now
        return self._cached_result


class TaskReporter:
    """Unified reporter adapter utilizing the EventBus."""

    def __init__(self, bus: RedisEventBus, cancel_token: RedisCancellationToken = None) -> None:
        self._bus = bus
        self._cancel_token = cancel_token
        self._throttle_interval = 0.5
        self._throttle_ts = 0.0
        self._total = 0

    def _check_cancel(self) -> None:
        if self._cancel_token and self._cancel_token.is_cancelled_sync():
            raise TaskCancelledError("Job cancelled by user.")

    def set_total(self, total: int) -> None:
        self._total = total

    def log(self, message: str) -> None:
        self._check_cancel()
        self._bus.publish_sync({"type": "log", "message": message})

    def progress(self, current: int, total: int, eta: str) -> None:
        self._check_cancel()
        if total > 0:
            self._total = total
        now = time.time()
        if now - self._throttle_ts >= self._throttle_interval or current == total:
            self._throttle_ts = now
            self._bus.publish_sync({"type": "progress", "current": current, "total": total, "eta": eta})

    def subtitle(self, item: Dict[str, Any]) -> None:
        self._check_cancel()
        self._bus.publish_sync({"type": "subtitle_new", "item": item})

    def subtitles_replace(self, items: list) -> None:
        """Push the final refined subtitle list after OCR aggregation."""
        self._check_cancel()
        self._bus.publish_sync({"type": "subtitles_replace", "items": items})

    def done(self, total: int = None) -> None:
        self._check_cancel()
        t = total if total is not None else self._total
        if t > 0:
            self._total = t
        self._bus.publish_sync({"type": "progress", "current": self._total or t, "total": self._total or t, "eta": "00:00"})


async def _run_job(
    ctx: Dict[str, Any],
    config: Dict[str, Any],
    body: Callable[[TaskReporter, RedisCancellationToken], Awaitable[Dict[str, Any]]],
) -> None:
    """Run a job body and always report its end. ``body`` returns the fields of a successful finish event."""
    client_id = config["client_id"]
    safe_filename = os.path.basename(config["filename"])
    job_id = ctx.get("job_id", "unknown")
    redis_conn: aioredis.Redis = ctx["redis"]

    bus = RedisEventBus(redis_conn, client_id, job_id, asyncio.get_running_loop())
    cancellation = RedisCancellationToken(job_id)

    # The finish event goes out before active_job is cleared: the other way round a client
    # asking for its status in between would see neither a job nor a result.
    try:
        result = await body(TaskReporter(bus, cancellation), cancellation)
        await bus.publish_async({"type": "finish", "success": True, **result})
    except (asyncio.CancelledError, TaskCancelledError):
        logging.info("Job %s cancelled.", job_id)
        await bus.publish_async({"type": "finish", "success": False, "error": "Task Cancelled"})
    except Exception as e:
        if await redis_conn.exists(f"job:{job_id}:cancel"):
            # Deleting a video cancels its jobs, and they may miss the file before they see the flag.
            logging.info("Job %s cancelled: %s", job_id, e)
            await bus.publish_async({"type": "finish", "success": False, "error": "Task Cancelled"})
            return
        logging.exception("Job %s failed", job_id)
        await bus.publish_async({"type": "finish", "success": False, "error": f"Task Failed: {e}"})
        raise
    finally:
        await redis_conn.srem(f"pending_jobs:{safe_filename}", job_id)
        await clear_active_job_if_match(redis_conn, client_id, job_id)


async def process_ocr_task(ctx: Dict[str, Any], config: Dict[str, Any]) -> None:
    async def body(reporter: TaskReporter, cancellation: RedisCancellationToken) -> Dict[str, Any]:
        # Before loading the model: the job may have been cancelled while it waited in the queue.
        if cancellation.is_cancelled_sync():
            raise TaskCancelledError("Job cancelled by user.")
        video_path = storage_manager.source_path(os.path.basename(config["filename"]))
        if video_path is None:
            raise FileNotFoundError("Source video file is no longer available. It may have been deleted.")

        items = await asyncio.to_thread(run_ocr_pipeline, video_path, config, reporter, cancellation)
        # The pipeline returns None only when it was cancelled.
        if items is None or cancellation.is_cancelled_sync():
            raise TaskCancelledError("Job cancelled by user.")
        return {"subtitles": items}

    await _run_job(ctx, config, body)


async def find_region_task(ctx: Dict[str, Any], config: Dict[str, Any]) -> None:
    async def body(reporter: TaskReporter, cancellation: RedisCancellationToken) -> Dict[str, Any]:
        if cancellation.is_cancelled_sync():
            raise TaskCancelledError("Job cancelled by user.")
        video_path = storage_manager.source_path(os.path.basename(config["filename"]))
        if video_path is None:
            raise FileNotFoundError("Source video file is no longer available. It may have been deleted.")
        found = await asyncio.to_thread(run_region_finder, video_path, config, reporter, cancellation)
        return {**found, "track": config["track"]}

    await _run_job(ctx, config, body)


async def render_blur_task(ctx: Dict[str, Any], config: Dict[str, Any]) -> None:
    async def body(reporter: TaskReporter, cancellation: RedisCancellationToken) -> Dict[str, Any]:
        task_config = RenderTaskConfig(**config)
        output_filename = await render_blur_pipeline(task_config, storage_manager, reporter, cancellation)
        return {"download_url": f"/api/video/download/{output_filename}", "download_filename": output_filename}

    await _run_job(ctx, config, body)


TASKS = {task.__name__: task for task in (process_ocr_task, find_region_task, render_blur_task)}


def prewarm_ocr() -> None:
    logging.info("Pre-warming OCR engine...")
    try:
        engine = get_paddle_engine(lang="en", use_gpu=True)
        dummy_frame = np.zeros((100, 100, 3), dtype=np.uint8)
        engine.predict_batch([dummy_frame])
        logging.info("OCR engine pre-warmed successfully.")
    except Exception as e:
        logging.error(f"Failed to pre-warm OCR: {e}")


async def report_interrupted_jobs(redis_conn: aioredis.Redis) -> None:
    """Tell clients about jobs that died with the previous worker, instead of leaving them waiting."""
    for job in await interrupted_jobs(redis_conn):
        logging.warning("Job %s was interrupted by a worker stop.", job.job_id)
        status = await redis_conn.get(f"job_status:{job.job_id}")
        # The worker may have died after the finish event: that result stands.
        if not status or json.loads(status).get("type") != "finish":

            async def body(_reporter: TaskReporter, cancellation: RedisCancellationToken) -> Dict[str, Any]:
                if cancellation.is_cancelled_sync():
                    raise TaskCancelledError("Job cancelled by user.")
                raise RuntimeError("The worker stopped before the job was finished.")

            await _run_safely(_run_job({"job_id": job.job_id, "redis": redis_conn}, job.config, body))
        else:
            await redis_conn.srem(f"pending_jobs:{os.path.basename(job.config['filename'])}", job.job_id)
            await clear_active_job_if_match(redis_conn, job.config["client_id"], job.job_id)
        await finish_job(redis_conn, job)


async def _run_safely(job: Awaitable[None]) -> None:
    """A failed job must not take the worker down. ``_run_job`` has already reported the error."""
    try:
        await job
    except Exception as e:
        logging.debug("Job failed: %s", e)


async def _run_until_stop(redis_conn: aioredis.Redis, job: QueuedJob, stop: asyncio.Event) -> None:
    """Run a job; if the worker is told to stop, cancel it the way a user would."""
    running = asyncio.create_task(_run_safely(TASKS[job.task]({"job_id": job.job_id, "redis": redis_conn}, job.config)))
    stopping = asyncio.create_task(stop.wait())
    await asyncio.wait({running, stopping}, return_when=asyncio.FIRST_COMPLETED)
    if stopping.done() and not running.done():
        # Cancelling the coroutine would leave the pipeline thread running.
        await redis_conn.setex(f"job:{job.job_id}:cancel", JOB_META_TTL_SEC, "1")
    stopping.cancel()
    await running


async def work(redis_conn: aioredis.Redis, stop: asyncio.Event) -> None:
    """Run queued jobs one at a time, because they all share one GPU, until ``stop`` is set."""
    while not stop.is_set():
        job = await take_job(redis_conn, timeout=1)
        if job is None:
            continue
        logging.info("Job %s started.", job.job_id)
        await _run_until_stop(redis_conn, job, stop)
        await finish_job(redis_conn, job)
        logging.info("Job %s ended.", job.job_id)


async def _heartbeat(redis_conn: aioredis.Redis) -> None:
    while True:
        try:
            await report_alive(redis_conn)
        except Exception as e:
            logging.warning("Heartbeat failed: %s", e)
        await asyncio.sleep(WORKER_ALIVE_TTL_SEC / 3)


async def main() -> None:
    logging.info("Worker starting up...")
    redis_conn = aioredis.from_url(settings.redis_url)
    # Before the model loads: clients of a crashed worker are already waiting.
    await report_interrupted_jobs(redis_conn)
    await asyncio.to_thread(prewarm_ocr)

    # After Paddle is loaded: it installs its own handlers, which kill the process at once.
    stop = asyncio.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(signum, stop.set)

    heartbeat = asyncio.create_task(_heartbeat(redis_conn))
    try:
        await work(redis_conn, stop)
    finally:
        heartbeat.cancel()
        await redis_conn.aclose()
        logging.info("Worker shut down.")


if __name__ == "__main__":
    asyncio.run(main())
