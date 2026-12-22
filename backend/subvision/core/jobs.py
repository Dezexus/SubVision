import json
import logging
from typing import Any

import redis.asyncio as aioredis
from redis.asyncio.client import Pipeline

logger = logging.getLogger(__name__)

ACTIVE_JOB_TTL_SEC = 86400
JOB_META_TTL_SEC = 86400
UPLOAD_SESSION_TTL_SEC = 86400


def active_job_key(client_id: str) -> str:
    """ID of the client's running or queued job."""
    return f"active_job:{client_id}"


def last_state_key(client_id: str) -> str:
    """The client's last finish event, until it is acknowledged."""
    return f"client_last_state:{client_id}"


def job_status_key(job_id: str) -> str:
    """The job's last progress or finish event."""
    return f"job_status:{job_id}"


def job_meta_key(job_id: str) -> str:
    return f"job_meta:{job_id}"


def cancel_key(job_id: str) -> str:
    """Set when the job has to stop; the worker polls it."""
    return f"job:{job_id}:cancel"


def pending_jobs_key(filename: str) -> str:
    """Set of jobs that need the stored file, which protects it from cleanup."""
    return f"pending_jobs:{filename}"


def upload_session_key(filename: str) -> str:
    """Original name of a file while it is being uploaded."""
    return f"session:{filename}"


def events_channel(client_id: str) -> str:
    """Pub/sub channel with the client's job events."""
    return f"ws_{client_id}"


# Delete active_job only if it still points at this job_id.
_CLEAR_ACTIVE_IF_MATCH = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""

# Keep active_job alive only while it still points at this job_id.
_EXTEND_ACTIVE_IF_MATCH = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('EXPIRE', KEYS[1], ARGV[2])
end
return 0
"""

# Delete client_last_state only if its job_id matches (ACK / consume).
_ACK_LAST_STATE_IF_MATCH = """
local raw = redis.call('GET', KEYS[1])
if not raw then
  return 0
end
if string.find(raw, ARGV[1], 1, true) then
  return redis.call('DEL', KEYS[1])
end
return 0
"""


def parse_client_id_from_job_id(job_id: str) -> str:
    """Extract client_id from `{ocr|find|blur}_{client_id}_{8hex}`."""
    if "_" not in job_id:
        return "unknown"
    parts = job_id.split("_")
    if len(parts) >= 3:
        return "_".join(parts[1:-1])
    if len(parts) == 2:
        return parts[1]
    return "unknown"


def job_kind(job_id: str) -> str:
    if job_id.startswith("blur_"):
        return "blur"
    if job_id.startswith("ocr_"):
        return "ocr"
    if job_id.startswith("find_"):
        return "find"
    return "unknown"


async def clear_active_job_if_match(
    redis_conn: aioredis.Redis,
    client_id: str,
    job_id: str,
) -> bool:
    """Remove active_job:{client} only when it still references job_id."""
    if not client_id or client_id == "unknown":
        return False
    cleared = await redis_conn.eval(_CLEAR_ACTIVE_IF_MATCH, 1, active_job_key(client_id), job_id)
    return bool(cleared)


async def ack_client_last_state(
    redis_conn: aioredis.Redis,
    client_id: str,
    job_id: str,
) -> bool:
    """Consume terminal client_last_state for this job (deliver-once)."""
    if not client_id or not job_id:
        return False
    # Match on JSON "job_id": "<id>" fragment to avoid deleting unrelated payloads.
    needle = f'"job_id": "{job_id}"'
    cleared = await redis_conn.eval(_ACK_LAST_STATE_IF_MATCH, 1, last_state_key(client_id), needle)
    return bool(cleared)


async def set_active_job(
    redis_conn: aioredis.Redis,
    client_id: str,
    job_id: str,
    filename: str,
) -> str | None:
    """Register active job + meta. Returns previous active job_id if any."""
    key = active_job_key(client_id)
    previous = await redis_conn.get(key)
    prev_id = previous.decode("utf-8") if previous else None

    meta = json.dumps(
        {
            "job_id": job_id,
            "client_id": client_id,
            "filename": filename,
            "kind": job_kind(job_id),
        },
        default=str,
    )
    pipe = redis_conn.pipeline()
    pipe.setex(key, ACTIVE_JOB_TTL_SEC, job_id)
    pipe.setex(job_meta_key(job_id), JOB_META_TTL_SEC, meta)
    pipe.delete(last_state_key(client_id))
    await pipe.execute()
    return prev_id if prev_id and prev_id != job_id else None


def extend_active_job(pipe: Pipeline, client_id: str, job_id: str) -> None:
    """Queue a TTL refresh of active_job, done only while the job is still the active one."""
    pipe.eval(_EXTEND_ACTIVE_IF_MATCH, 1, active_job_key(client_id), job_id, ACTIVE_JOB_TTL_SEC)


async def get_job_meta(redis_conn: aioredis.Redis, job_id: str) -> dict[str, Any] | None:
    raw = await redis_conn.get(job_meta_key(job_id))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None


async def cancel_job(
    redis_conn: aioredis.Redis,
    job_id: str,
    client_id: str | None = None,
) -> None:
    """Ask the worker to stop a job and release the client's active_job (CAS).

    The flag outlives any wait in the queue. The pipeline polls it, because cancelling
    the coroutine would leave the pipeline thread running on the GPU.
    """
    try:
        await redis_conn.setex(cancel_key(job_id), ACTIVE_JOB_TTL_SEC, "1")

        if client_id is None:
            client_id = parse_client_id_from_job_id(job_id)

        if client_id and client_id != "unknown":
            await clear_active_job_if_match(redis_conn, client_id, job_id)

        logger.info("Cancellation requested for %s", job_id)
    except Exception as e:
        logger.error("Failed to cancel job %s: %s", job_id, e)
