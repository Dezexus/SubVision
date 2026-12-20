import functools
import logging
import os
import av
import cv2
import numpy as np
from contextlib import contextmanager
from typing import Iterator, Optional, Tuple, Dict, Any, NamedTuple

from subvision.core.config import settings
from subvision.core.timeline import get_timeline
from subvision.core.filters import denoise_frame

logger = logging.getLogger(__name__)


class VideoInfo(NamedTuple):
    """Preliminary video metadata struct."""

    frame: Optional[np.ndarray]
    total_frames: int
    corrected_width: int


def get_video_dar(video_path: str) -> Optional[float]:
    """Calculate the Display Aspect Ratio using PyAV."""
    try:
        with av.open(video_path) as container:
            stream = container.streams.video[0]
            if stream.display_aspect_ratio:
                return float(stream.display_aspect_ratio)
            if stream.sample_aspect_ratio and stream.width and stream.height:
                return (stream.width / stream.height) * float(stream.sample_aspect_ratio)
            return None
    except Exception:
        return None


def get_video_metadata(video_path: str) -> Dict[str, Any]:
    """Retrieve essential video metadata using PyAV."""
    try:
        with av.open(video_path) as container:
            stream = container.streams.video[0]
            fps = float(stream.average_rate) if stream.average_rate else 25.0
            total_frames = stream.frames
            if total_frames <= 0:
                # Matroska and WebM store no frame count, and often no stream duration.
                total_frames = get_timeline(video_path).frame_count
            pixel_format = stream.codec_context.format
            bit_depth = max((c.bits for c in pixel_format.components), default=8) if pixel_format else 8
            return {
                "width": stream.codec_context.width,
                "height": stream.codec_context.height,
                "fps": fps,
                "total_frames": total_frames,
                "bit_depth": bit_depth,
            }
    except Exception as e:
        raise RuntimeError(f"Metadata extraction failed: {e}")


def _correct_sar(frame: np.ndarray, src_width: int, src_height: int, dar: float) -> np.ndarray:
    """Adjust frame dimensions to match the display aspect ratio."""
    current_par = src_width / src_height
    if abs(current_par - dar) < 1e-3:
        return frame
    new_width = int(round(src_height * dar))
    if new_width == src_width:
        return frame
    return cv2.resize(frame, (new_width, src_height), interpolation=cv2.INTER_CUBIC)


@functools.lru_cache(maxsize=32)
def _extract_frame_cached(video_path: str, mtime: float, frame_index: float, dar: Optional[float] = None) -> Optional[Tuple[np.ndarray, int]]:
    """Extract the frame shown at ``frame_index / fps``, counted from the first video frame."""
    try:
        with av.open(video_path) as container:
            stream = container.streams.video[0]
            fps = float(stream.average_rate) if stream.average_rate else 25.0
            base = float(stream.time_base)
            origin = (stream.start_time or 0) * base
            target = frame_index / fps
            container.seek(int((target + origin) / base), stream=stream, backward=True)

            # The last frame that starts by the target; half a frame absorbs timestamp rounding.
            chosen = None
            time = -1 / fps
            for frame in container.decode(stream):
                time = frame.pts * base - origin if frame.pts is not None else time + 1 / fps
                if chosen is not None and time > target + 0.5 / fps:
                    break
                chosen = frame
            if chosen is None:
                return None

            img = chosen.to_ndarray(format="bgr24")
            h, w = img.shape[:2]
            if dar is None:
                dar = get_video_dar(video_path)
            if dar is not None and abs(dar - (w / h)) > 1e-3:
                return _correct_sar(img, w, h, dar), int(round(h * dar))
            return img, w
    except Exception as e:
        logger.warning("Frame %s of %s could not be read: %s", frame_index, video_path, e)
    return None


def extract_frame_cv2(video_path: str, frame_index: float, dar: Optional[float] = None) -> Optional[Tuple[np.ndarray, int]]:
    """Extract frame resolving file modification time to prevent stale cache entries."""
    if not video_path or not os.path.exists(video_path):
        return None
    mtime = os.path.getmtime(video_path)
    return _extract_frame_cached(video_path, mtime, frame_index, dar)


@contextmanager
def _open_video_container(video_path: str, use_hwaccel: bool = True) -> Iterator[av.container.InputContainer]:
    """Open a video container, optionally with CUDA NVDEC hardware decoding."""
    hwaccel_options = {"hwaccel": "cuda", "hwaccel_device": "0"}
    if use_hwaccel and settings.use_nvdec:
        try:
            with av.open(video_path, options=hwaccel_options) as container:
                yield container
                return
        except Exception as e:
            logger.debug("NVDEC open failed, falling back to software decode: %s", e)

    with av.open(video_path) as container:
        yield container


def iter_frames(video_path: str, step: int = 1, fps: float = 25.0, total: int = 0, width: int = 0, height: int = 0, use_hwaccel: bool = True):
    """Yield video frames sequentially using PyAV."""
    with _open_video_container(video_path, use_hwaccel=use_hwaccel) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        frame_idx = 0
        for frame in container.decode(stream):
            if frame_idx % step == 0:
                img = frame.to_ndarray(format="bgr24")
                timestamp = frame_idx / fps
                yield frame_idx, timestamp, img
            frame_idx += 1


def get_video_info(video_path: str) -> VideoInfo:
    """Get preliminary video metadata and the first frame."""
    if not video_path:
        return VideoInfo(None, 1, 0)
    dar = get_video_dar(video_path)
    result = extract_frame_cv2(video_path, 0, dar=dar)
    if result is None:
        return VideoInfo(None, 1, 0)
    frame, corrected_width = result
    meta = get_video_metadata(video_path)
    frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) if frame is not None else None
    return VideoInfo(frame_rgb, meta["total_frames"], corrected_width)


def get_frame_image(video_path: str, frame_index: int) -> np.ndarray | None:
    """Retrieve a single frame as an RGB numpy array."""
    dar = get_video_dar(video_path)
    result = extract_frame_cv2(video_path, frame_index, dar=dar)
    if result is None:
        return None
    frame, _ = result
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


def generate_video_preview(video_path: str, frame_index: int, roi_override: list[int] | None) -> np.ndarray | None:
    """Generate a processed preview image applying ROI and filters."""
    if not video_path:
        return None
    dar = get_video_dar(video_path)
    result = extract_frame_cv2(video_path, frame_index, dar=dar)
    if result is None:
        return None
    frame_bgr, corrected_width = result
    original_height = frame_bgr.shape[0]
    if roi_override and len(roi_override) == 4 and roi_override[2] > 0 and roi_override[3] > 0:
        x, y, w, h = roi_override
        scale_x = corrected_width / frame_bgr.shape[1]
        x_corr = int(round(x * scale_x))
        w_corr = int(round(w * scale_x))
        y_corr = y
        h_corr = h
        x_corr = max(0, min(x_corr, corrected_width - 1))
        y_corr = max(0, min(y_corr, original_height - 1))
        w_corr = min(w_corr, corrected_width - x_corr)
        h_corr = min(h_corr, original_height - y_corr)
        if w_corr > 0 and h_corr > 0:
            frame_roi = frame_bgr[y_corr : y_corr + h_corr, x_corr : x_corr + w_corr]
        else:
            frame_roi = frame_bgr
    else:
        frame_roi = frame_bgr
    if frame_roi.size == 0:
        return None

    return denoise_frame(frame_roi, strength=3.0)
