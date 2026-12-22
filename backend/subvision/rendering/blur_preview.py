import functools
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from subvision.core.timeline import get_timeline
from subvision.core.video_io import extract_frame_cv2, get_video_metadata
from subvision.rendering.effects.blur import apply_blur_to_frame
from subvision.rendering.effects.inpainting import (
    Reference,
    _apply_hybrid_inpaint,
    cue_frame_range,
    cue_text_mask,
    cue_work_area,
    generate_text_mask,
)
from subvision.rendering.geometry import calculate_text_roi

Roi = Tuple[int, int, int, int]
Span = Tuple[float, float]


@dataclass(frozen=True)
class PreviewCue:
    """A cue on screen with its track's settings."""

    text: str
    settings: Dict[str, Any]
    # Real start and end in seconds. Without them hybrid builds its mask from the previewed frame alone.
    span: Optional[Span] = None
    # Spans of the track's other cues close to this one, where no clean frame can be taken.
    nearby: Tuple[Span, ...] = ()
    # Where the text was recognised.
    box: Optional[Roi] = None


def generate_blur_preview(video_path: str, frame_index: int, cues: List[PreviewCue]) -> Optional[np.ndarray]:
    """Single-frame preview matching render behaviour. Without cues the frame is unchanged."""
    cached = extract_frame_cv2(video_path, frame_index)
    if cached is None:
        return None
    frame = cached[0].copy()
    height, width = frame.shape[:2]

    for cue in cues:
        text = cue.text.strip()
        roi = calculate_text_roi(text, width, height, cue.settings, cue.box)
        if not text or roi[2] <= 0 or roi[3] <= 0:
            continue
        if cue.settings.get("mode", "hybrid") != "hybrid":
            frame = apply_blur_to_frame(frame, roi, cue.settings)
            continue
        font_size_px = int(cue.settings.get("font_size", 21))
        if cue.span is None:
            work_roi, work_mask = cue_text_mask([generate_text_mask(frame, roi, font_size_px)], roi, max(2, int(font_size_px * 0.2)))
            references: Tuple[Reference, ...] = ()
        else:
            work_roi, work_mask, references = _cue_work_area(video_path, os.path.getmtime(video_path), roi, font_size_px, cue.span, cue.nearby)
        frame = _apply_hybrid_inpaint(
            frame,
            work_roi,
            font_size_px,
            mask=work_mask,
            apply_residual_blur=True,
            blur_settings=cue.settings,
            grain_seed=frame_index,
            references=references,
        )
    return frame


# Cached, since it decodes several frames and stays the same for every frame of the cue.
@functools.lru_cache(maxsize=64)
def _cue_work_area(video_path: str, _mtime: float, roi: Roi, font_size_px: int, span: Span, nearby: Tuple[Span, ...]) -> Tuple[Roi, np.ndarray, Tuple[Reference, ...]]:
    """The region, mask and background frames the render would use for the cue."""
    timeline = get_timeline(video_path)
    meta = get_video_metadata(video_path)
    fps, total_frames = meta["fps"], meta["total_frames"]

    def frames(real: Span) -> Tuple[int, int]:
        return cue_frame_range(timeline.to_nominal({"start": real[0], "end": real[1]}), fps, total_frames)

    def read_frame(index: int) -> Optional[np.ndarray]:
        extracted = extract_frame_cv2(video_path, timeline.frame_to_time(index) * fps)
        return extracted[0] if extracted else None

    busy = np.zeros(max(total_frames, 1), dtype=bool)
    for other in (span, *nearby):
        busy[slice(*frames(other))] = True
    return cue_work_area(roi, font_size_px, frames(span), fps, total_frames, busy, read_frame)
