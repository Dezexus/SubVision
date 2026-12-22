"""Every way a job can end must reach the client and free its Redis state."""

import asyncio
import json
import threading
import time

import fakeredis
import pytest

from subvision import worker
from subvision.core.exceptions import TaskCancelledError
from subvision.core.jobs import set_active_job
from subvision.core.queue import QUEUE_KEY, RUNNING_KEY, enqueue_job, take_job
from subvision.main import app

CLIENT = "client1"
FILE = "video.mp4"
OCR_JOB = f"ocr_{CLIENT}_ab12cd34"
BLUR_JOB = f"blur_{CLIENT}_ab12cd34"
CONFIGS = {
    OCR_JOB: {"client_id": CLIENT, "filename": FILE},
    BLUR_JOB: {"client_id": CLIENT, "filename": FILE, "subtitles": [], "blur_settings": {}},
}


@pytest.fixture
async def redis_conn(monkeypatch):
    server = fakeredis.FakeServer()
    monkeypatch.setattr(worker, "_sync_redis_client", fakeredis.FakeRedis(server=server))
    conn = fakeredis.FakeAsyncRedis(server=server)
    yield conn
    await conn.aclose()


async def _run(monkeypatch, redis_conn, job_id, outcome):
    """Run a job whose pipeline returns ``outcome``, raises it, or calls it."""

    def finish():
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome() if callable(outcome) else outcome

    async def render(*_args):
        return finish()

    monkeypatch.setattr(worker, "run_ocr_pipeline", lambda *_args: finish())
    monkeypatch.setattr(worker, "render_blur_pipeline", render)
    monkeypatch.setattr(worker.storage_manager, "source_path", lambda key: key)

    await redis_conn.sadd(f"pending_jobs:{FILE}", job_id)
    if not await redis_conn.exists(f"active_job:{CLIENT}"):
        await set_active_job(redis_conn, CLIENT, job_id, FILE)
    task = worker.process_ocr_task if job_id == OCR_JOB else worker.render_blur_task
    await task({"job_id": job_id, "redis": redis_conn}, CONFIGS[job_id])


async def _final_state(redis_conn, job_id):
    state = json.loads(await redis_conn.get(f"client_last_state:{CLIENT}"))
    assert state["type"] == "finish" and state["job_id"] == job_id
    assert json.loads(await redis_conn.get(f"job_status:{job_id}")) == state
    assert not await redis_conn.exists(f"active_job:{CLIENT}")
    assert not await redis_conn.exists(f"pending_jobs:{FILE}")
    return state


async def test_ocr_success(monkeypatch, redis_conn):
    await _run(monkeypatch, redis_conn, OCR_JOB, [{"id": 1, "text": "Hi"}])
    state = await _final_state(redis_conn, OCR_JOB)
    assert state["success"] is True and state["subtitles"] == [{"id": 1, "text": "Hi"}]


async def test_render_success(monkeypatch, redis_conn):
    await _run(monkeypatch, redis_conn, BLUR_JOB, "out.mp4")
    state = await _final_state(redis_conn, BLUR_JOB)
    assert state["success"] is True and state["download_url"] == "/api/video/download/out.mp4"


@pytest.mark.parametrize("job_id", [OCR_JOB, BLUR_JOB])
async def test_cancelled(monkeypatch, redis_conn, job_id):
    await _run(monkeypatch, redis_conn, job_id, TaskCancelledError("stop"))
    state = await _final_state(redis_conn, job_id)
    assert state["success"] is False and state["error"] == "Task Cancelled"


async def test_job_cancelled_while_queued_never_starts(monkeypatch, redis_conn):
    await redis_conn.set(f"job:{OCR_JOB}:cancel", "1")
    await _run(monkeypatch, redis_conn, OCR_JOB, AssertionError("the pipeline must not run"))
    assert (await _final_state(redis_conn, OCR_JOB))["error"] == "Task Cancelled"


@pytest.mark.parametrize("job_id", [OCR_JOB, BLUR_JOB])
async def test_crash_is_reported(monkeypatch, redis_conn, job_id):
    with pytest.raises(RuntimeError):
        await _run(monkeypatch, redis_conn, job_id, RuntimeError("boom"))
    state = await _final_state(redis_conn, job_id)
    assert state["success"] is False and state["error"] == "Task Failed: boom"


async def test_deleting_the_video_of_a_running_job_is_a_cancellation(monkeypatch, redis_conn):
    def video_deleted():
        worker.get_sync_redis().set(f"job:{OCR_JOB}:cancel", "1")
        raise FileNotFoundError(FILE)

    await _run(monkeypatch, redis_conn, OCR_JOB, video_deleted)
    assert (await _final_state(redis_conn, OCR_JOB))["error"] == "Task Cancelled"


async def test_nothing_follows_the_finish_event(redis_conn):
    await set_active_job(redis_conn, CLIENT, OCR_JOB, FILE)
    bus = worker.RedisEventBus(redis_conn, CLIENT, OCR_JOB, asyncio.get_running_loop())
    await bus.publish_async({"type": "progress", "current": 1, "total": 2, "eta": ""})
    assert json.loads(await redis_conn.get(f"job_status:{OCR_JOB}"))["current"] == 1
    await bus.publish_async({"type": "finish", "success": True})
    await bus.publish_async({"type": "progress", "current": 2, "total": 2, "eta": ""})
    for key in (f"job_status:{OCR_JOB}", f"client_last_state:{CLIENT}"):
        assert json.loads(await redis_conn.get(key))["type"] == "finish"


async def test_progress_extends_only_its_own_active_job(redis_conn):
    await redis_conn.set(f"active_job:{CLIENT}", OCR_JOB, ex=10)
    loop = asyncio.get_running_loop()
    await worker.RedisEventBus(redis_conn, CLIENT, BLUR_JOB, loop).publish_async({"type": "progress"})
    assert await redis_conn.ttl(f"active_job:{CLIENT}") <= 10
    await worker.RedisEventBus(redis_conn, CLIENT, OCR_JOB, loop).publish_async({"type": "progress"})
    assert await redis_conn.ttl(f"active_job:{CLIENT}") > 10


async def test_replaced_job_leaves_its_successor_active(monkeypatch, redis_conn):
    await set_active_job(redis_conn, CLIENT, BLUR_JOB, FILE)
    await _run(monkeypatch, redis_conn, OCR_JOB, TaskCancelledError("replaced"))
    assert await redis_conn.get(f"active_job:{CLIENT}") == BLUR_JOB.encode()


async def _enqueue(redis_conn, job_id, task="process_ocr_task"):
    await redis_conn.sadd(f"pending_jobs:{FILE}", job_id)
    await set_active_job(redis_conn, CLIENT, job_id, FILE)
    await enqueue_job(redis_conn, task, job_id, CONFIGS[job_id])


async def _work_until(redis_conn, condition):
    stop = asyncio.Event()
    working = asyncio.create_task(worker.work(redis_conn, stop))
    async with asyncio.timeout(10):
        while not await condition():
            await asyncio.sleep(0.01)
        stop.set()
        await working


async def test_jobs_run_in_order_and_a_failure_does_not_stop_the_worker(monkeypatch, redis_conn):
    seen = []

    def ocr(_path, config, *_args):
        seen.append(config["filename"])
        if len(seen) == 1:
            raise RuntimeError("boom")
        return []

    monkeypatch.setattr(worker, "run_ocr_pipeline", ocr)
    monkeypatch.setattr(worker.storage_manager, "source_path", lambda key: key)
    for name in ("first.mp4", "second.mp4"):
        await enqueue_job(redis_conn, "process_ocr_task", f"ocr_{CLIENT}_{name[:5]}", {"client_id": CLIENT, "filename": name})

    async def both_done():
        return len(seen) == 2

    await _work_until(redis_conn, both_done)
    assert seen == ["first.mp4", "second.mp4"]
    assert not await redis_conn.exists(QUEUE_KEY, RUNNING_KEY)


async def test_stopping_the_worker_cancels_the_running_job(monkeypatch, redis_conn):
    started = threading.Event()

    def ocr(_path, _config, _reporter, cancellation):
        started.set()
        deadline = time.monotonic() + 8
        while not cancellation.is_cancelled_sync() and time.monotonic() < deadline:
            time.sleep(0.02)

    monkeypatch.setattr(worker, "run_ocr_pipeline", ocr)
    monkeypatch.setattr(worker.storage_manager, "source_path", lambda key: key)
    await _enqueue(redis_conn, OCR_JOB)

    async def is_started():
        return started.is_set()

    await _work_until(redis_conn, is_started)
    assert await redis_conn.exists(f"job:{OCR_JOB}:cancel")
    assert (await _final_state(redis_conn, OCR_JOB))["error"] == "Task Cancelled"
    assert not await redis_conn.exists(QUEUE_KEY, RUNNING_KEY)


@pytest.mark.parametrize("cancelled, error", [(False, "Task Failed: The worker stopped before the job was finished."), (True, "Task Cancelled")])
async def test_job_lost_in_a_crash_is_reported_at_the_next_start(redis_conn, cancelled, error):
    await _enqueue(redis_conn, OCR_JOB)
    await take_job(redis_conn, timeout=1)
    if cancelled:
        await redis_conn.set(f"job:{OCR_JOB}:cancel", "1")

    await worker.report_interrupted_jobs(redis_conn)
    state = await _final_state(redis_conn, OCR_JOB)
    assert state["success"] is False and state["error"] == error
    assert not await redis_conn.exists(QUEUE_KEY, RUNNING_KEY)


async def test_result_sent_just_before_a_crash_stands(redis_conn):
    await _enqueue(redis_conn, OCR_JOB)
    await take_job(redis_conn, timeout=1)
    bus = worker.RedisEventBus(redis_conn, CLIENT, OCR_JOB, asyncio.get_running_loop())
    await bus.publish_async({"type": "finish", "success": True, "subtitles": []})

    await worker.report_interrupted_jobs(redis_conn)
    assert (await _final_state(redis_conn, OCR_JOB))["success"] is True
    assert not await redis_conn.exists(RUNNING_KEY)


async def test_every_start_route_queues_a_task_the_worker_knows(client, redis_conn, monkeypatch):
    app.state.redis = redis_conn
    monkeypatch.setattr("subvision.api.routers.processing.storage_manager.touch", lambda _name: None)
    base = {"filename": FILE, "client_id": CLIENT}
    requests = {
        "start": base,
        "find_region": {**base, "exclude": [[1, 2, 3, 4]]},
        "render_blur": {**base, "subtitles": [{"id": 1, "text": "Привет"}], "blur_settings": {}},
    }
    for route, body in requests.items():
        job_id = (await client.post(f"/api/process/{route}", json=body)).json()["job_id"]
        job = await take_job(redis_conn, timeout=1)
        assert job.job_id == job_id and job.task in worker.TASKS
        assert all(job.config[key] == value for key, value in body.items() if key != "blur_settings")
