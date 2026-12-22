import logging
import uuid
import json
import asyncio
from fastapi import APIRouter, HTTPException, UploadFile, File, Request
from fastapi.responses import StreamingResponse
from io import BytesIO
import cv2
from pydantic import BaseModel

from subvision.api.schemas import FindRegionConfig, ProcessConfig, RenderConfig, BlurPreviewConfig, BlurSettings
from subvision.api.dependencies import get_video_path
from subvision.core.storage import storage_manager
from subvision.core.utils import validate_filename
from subvision.core.jobs import ACTIVE_JOB_TTL_SEC, cancel_job, clear_active_job_if_match, set_active_job
from subvision.core.queue import enqueue_job
from subvision.rendering.blur_preview import PreviewCue, generate_blur_preview
from subvision.processing.subtitle_parser import parse_srt
from subvision.processing.presets import get_all_presets, get_supported_languages, get_preset_config

logger = logging.getLogger(__name__)
router = APIRouter()


async def _register_active_job(redis_conn, client_id: str, job_id: str, filename: str) -> None:
    """Mark job active, store meta, cancel any previous active job for this client."""
    safe_filename = validate_filename(filename)
    pending_key = f"pending_jobs:{safe_filename}"
    await redis_conn.sadd(pending_key, job_id)
    # A job lost in a worker crash must not protect its file from cleanup forever.
    await redis_conn.expire(pending_key, ACTIVE_JOB_TTL_SEC)
    await asyncio.to_thread(storage_manager.touch, safe_filename)
    previous = await set_active_job(redis_conn, client_id, job_id, safe_filename)
    seed = json.dumps(
        {"type": "progress", "current": 0, "total": 0, "eta": "...", "job_id": job_id},
        default=str,
    )
    await redis_conn.setex(f"job_status:{job_id}", 86400, seed)
    if previous:
        logger.info("Replacing active job %s with %s for client %s", previous, job_id, client_id)
        await cancel_job(redis_conn, previous, client_id)


async def _start_job(request: Request, kind: str, task: str, config: BaseModel) -> dict[str, str]:
    """Register a job and queue it, in that order: a job that fails at once must not be registered after its own cleanup."""
    redis_conn = request.app.state.redis
    job_id = f"{kind}_{config.client_id}_{uuid.uuid4().hex[:8]}"
    await _register_active_job(redis_conn, config.client_id, job_id, config.filename)
    try:
        await enqueue_job(redis_conn, task, job_id, config.model_dump(mode="json"))
    except Exception:
        await clear_active_job_if_match(redis_conn, config.client_id, job_id)
        await redis_conn.srem(f"pending_jobs:{config.filename}", job_id)
        raise
    return {"status": "queued", "job_id": job_id}


class StopRequest(BaseModel):
    """Model for stop request."""

    job_id: str


@router.get("/presets")
async def get_presets():
    """Get all presets."""
    return get_all_presets()


@router.get("/languages")
async def get_languages():
    """Get all languages."""
    return get_supported_languages()


@router.get("/blur-defaults")
async def get_blur_defaults():
    """Get default blur settings."""
    return BlurSettings().model_dump()


@router.get("/process-defaults")
async def get_process_defaults():
    """Get default process configuration."""
    config = get_preset_config("⚖️ Balance")
    return {
        **config,
        "preset": "⚖️ Balance",
        "languages": "en",
        "conf_threshold": config["min_conf"],
    }


@router.post("/start")
async def start_process(config: ProcessConfig, request: Request):
    """Start OCR process."""
    validate_filename(config.filename)
    try:
        return await _start_job(request, "ocr", "process_ocr_task", config)
    except Exception as e:
        logger.error(f"Failed to enqueue task: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/find_region")
async def find_region(config: FindRegionConfig, request: Request):
    """Look for the subtitles over the whole video."""
    validate_filename(config.filename)
    try:
        return await _start_job(request, "find", "find_region_task", config)
    except Exception as e:
        logger.error(f"Failed to enqueue task: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/stop")
async def stop_process(req: StopRequest, request: Request):
    """Stop processing job."""
    await cancel_job(request.app.state.redis, req.job_id)
    return {"status": "stopping", "job_id": req.job_id}


@router.post("/import_srt")
async def import_srt(file: UploadFile = File(...)):
    """Import subtitles from file; `skipped_lines` are the lines of cues that could not be read."""
    try:
        content = await file.read()
        content_str = content.decode("utf-8")
        subtitles, skipped = parse_srt(content_str)
        return {"subtitles": subtitles, "skipped_lines": skipped}
    except UnicodeDecodeError:
        try:
            content_str = content.decode("cp1252")
            subtitles, skipped = parse_srt(content_str)
            return {"subtitles": subtitles, "skipped_lines": skipped}
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid file encoding")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse SRT: {str(e)}")


@router.post("/preview_blur")
async def preview_blur_frame(config: BlurPreviewConfig):
    """Preview blur effect."""
    video_path = get_video_path(config.filename)

    try:
        preview_image = await asyncio.to_thread(
            generate_blur_preview,
            video_path=video_path,
            frame_index=config.frame_index,
            cues=[
                PreviewCue(
                    cue.text,
                    cue.blur_settings.model_dump(),
                    None if cue.start is None or cue.end is None else (cue.start, cue.end),
                    tuple(cue.nearby),
                    cue.box,
                )
                for cue in config.cues
            ],
        )
        if preview_image is None:
            raise HTTPException(status_code=500, detail="Failed to generate preview")

        _, encoded_img = cv2.imencode(".jpg", preview_image)
        return StreamingResponse(BytesIO(encoded_img.tobytes()), media_type="image/jpeg")

    except Exception as e:
        logger.error(f"Preview generation failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/render_blur")
async def render_blur_video(config: RenderConfig, request: Request):
    """Start render blur process."""
    validate_filename(config.filename)
    try:
        return await _start_job(request, "blur", "render_blur_task", config)
    except Exception as e:
        logger.error(f"Failed to enqueue render task: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
