import asyncio
import logging
import os
import tempfile
import time
from typing import List, Tuple

import numpy as np

from subvision.rendering.interfaces import Reporter, Storage, CancellationToken
from subvision.core.export_names import export_stem, export_with_suffix
from subvision.rendering.models import RenderTaskConfig
from subvision.rendering.deep_color import DeepFrame, apply_effect, iter_deep_frames, read_color_info
from subvision.rendering.effects.interface import Effect
from subvision.rendering.video_writer import AsyncVideoWriter
from subvision.rendering.transcoder import FFmpegTranscoder
from subvision.core.exceptions import TaskCancelledError
from subvision.core.gpu_utils import release_paddle_gpu_memory
from subvision.core.parallel import map_ordered
from subvision.core.timeline import Timeline, get_timeline
from subvision.core.video_io import get_video_dar, get_video_metadata, iter_frames

logger = logging.getLogger(__name__)

# OpenCV releases the GIL, so threads are enough. The encoder needs some cores too.
_EFFECT_WORKERS = max(1, min(8, (os.cpu_count() or 2) - 2))


def _process_frames_sync(
    local_video_path: str,
    total_frames: int,
    fps: float,
    effects: List[Effect],
    writer: AsyncVideoWriter,
    timeline: Timeline,
    reporter: Reporter,
    cancellation: CancellationToken,
    deep: bool = False,
) -> int:
    frame_idx = 0
    t0 = time.time()
    reporter.progress(0, total_frames, "...")

    def apply_effects(item: Tuple[int, np.ndarray | DeepFrame]) -> Tuple[int, np.ndarray | DeepFrame]:
        f_idx, source = item

        def run(image: np.ndarray) -> np.ndarray:
            for effect in effects:
                image = effect.apply(image, f_idx)
            return image

        return f_idx, apply_effect(source, run) if isinstance(source, DeepFrame) else run(source)

    frames = iter_deep_frames(local_video_path) if deep else ((i, image) for i, _, image in iter_frames(local_video_path, fps=fps))
    for f_idx, frame in map_ordered(apply_effects, frames, _EFFECT_WORKERS):
        if cancellation.is_cancelled_sync():
            raise TaskCancelledError("User cancelled during frame writing")

        writer.write(frame, timeline.frame_to_time(f_idx))
        frame_idx += 1

        progress_total = max(total_frames, frame_idx)
        if frame_idx == 1 or frame_idx % 10 == 0:
            elapsed = max(time.time() - t0, 1e-3)
            fps_done = frame_idx / elapsed
            remaining = max(0, progress_total - frame_idx)
            eta_sec = int(remaining / fps_done) if fps_done > 0 else 0
            eta = f"{eta_sec // 60:02d}:{eta_sec % 60:02d}"
            reporter.progress(frame_idx, progress_total, eta)
            if frame_idx == 1 or frame_idx % 100 == 0:
                logger.info(
                    "Render progress: %d/%d (%.1f fps, ETA %s)",
                    frame_idx,
                    progress_total,
                    fps_done,
                    eta,
                )

    done_total = max(frame_idx, 1)
    reporter.progress(done_total, done_total, "00:00")
    reporter.done(done_total)
    return frame_idx


async def render_blur_pipeline(
    task_config: RenderTaskConfig,
    storage: Storage,
    reporter: Reporter,
    cancellation: CancellationToken,
) -> str:
    filename = task_config.filename
    safe_filename = os.path.basename(filename)
    ext = os.path.splitext(safe_filename)[1] or ".mp4"
    if ext.lower() == ".webm":
        # WebM does not allow H.264, which the writer produces.
        ext = ".mkv"
    stem = export_stem(task_config.original_filename, safe_filename)

    overall_start = time.time()

    await asyncio.to_thread(release_paddle_gpu_memory)

    with tempfile.TemporaryDirectory() as tmpdir:
        local_video_path = os.path.join(tmpdir, safe_filename)

        reporter.log("Downloading video from storage...")
        dl_start = time.time()
        dl_ok = await storage.copy_from(safe_filename, local_video_path)
        dl_time = time.time() - dl_start
        logger.info(f"Video download completed in {dl_time:.2f} seconds")

        if not dl_ok:
            raise FileNotFoundError(f"Source video file '{safe_filename}' not found in storage.")

        if cancellation.is_cancelled_sync():
            raise TaskCancelledError("User cancelled before processing")

        meta = await asyncio.to_thread(get_video_metadata, local_video_path)
        timeline = await asyncio.to_thread(get_timeline, local_video_path)
        dar = await asyncio.to_thread(get_video_dar, local_video_path)
        width = meta["width"]
        height = meta["height"]
        fps = meta["fps"]
        total_frames = meta["total_frames"]

        deep = meta["bit_depth"] > 8
        if deep and ext.lower() == ".avi":
            # AVI does not hold HEVC, the 10-bit output.
            ext = ".mkv"
        output_filename = export_with_suffix(stem, f"_blurred{ext}")
        # MP4 always has decoding times, which adding HDR metadata needs; Matroska may not.
        temp_render_path = os.path.join(tmpdir, "temp_render.mp4" if deep else "temp_" + output_filename)
        final_output_path = os.path.join(tmpdir, output_filename)

        # One effect per track: each region has its own position, size and mode.
        track_effects = task_config.build_track_effects()
        effects: List[Effect] = [effect for effect, _ in track_effects]
        for effect, track_subtitles in track_effects:
            # In a thread: it decodes frames, and the event loop has to keep the worker's heartbeat going.
            await asyncio.to_thread(
                effect.prepare,
                subtitles=[timeline.to_nominal(sub) for sub in track_subtitles],
                width=width,
                height=height,
                fps=fps,
                total_frames=total_frames,
                video_path=local_video_path,
            )

        writer = AsyncVideoWriter(
            temp_render_path,
            fps,
            (width, height),
            task_config.blur_settings.encoder,
            quality=task_config.blur_settings.quality,
            variable_rate=timeline.is_vfr,
            color=await asyncio.to_thread(read_color_info, local_video_path) if deep else None,
        )

        try:
            frame_idx = await asyncio.to_thread(
                _process_frames_sync,
                local_video_path,
                total_frames,
                fps,
                effects,
                writer,
                timeline,
                reporter,
                cancellation,
                deep,
            )
        finally:
            await asyncio.to_thread(writer.close)

        logger.info(f"Frame writing completed ({frame_idx} frames)")

        if cancellation.is_cancelled_sync():
            raise TaskCancelledError("User cancelled after writing")

        done_total = max(frame_idx, 1)
        reporter.progress(done_total, done_total, "00:00")
        reporter.log("Muxing audio and restoring aspect ratio...")
        await FFmpegTranscoder.transcode_with_audio(
            temp_video=temp_render_path,
            original_video=local_video_path,
            output_path=final_output_path,
            dar=dar,
            video_offset=timeline.start_offset,
            cancel=cancellation,
            hevc=deep,
        )

        reporter.progress(done_total, done_total, "00:00")
        reporter.log("Uploading result...")
        up_ok = await storage.copy_to(final_output_path, output_filename)
        if not up_ok:
            raise RuntimeError("Failed to upload the final rendered video to storage.")

        reporter.progress(done_total, done_total, "00:00")
        total_elapsed = time.time() - overall_start
        logger.info(f"Total render time: {total_elapsed:.2f} seconds")

        return output_filename
