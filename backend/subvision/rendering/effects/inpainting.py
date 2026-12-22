"""Hybrid OpenCV inpainting for burned-in subtitle removal.

Contract: always hide the subtitle inside an active cue ROI.
Where the scene is the same as in a frame next to the cue, the background under the
text comes from that frame. Elsewhere clean TELEA fill is best-effort and band-limited
blur is the reliability floor.

``text_mask`` finds the text, ``references`` the frames next to the cue, and
``composition`` draws the result.
"""

import logging
from collections.abc import Callable
from typing import Any, NamedTuple

import numpy as np

from subvision.core.timeline import get_timeline
from subvision.core.video_io import extract_frame_cv2
from subvision.domain.models import BlurSettings
from subvision.rendering.cue_frames import clean_frame_indexes, covered_frames, cue_frame_range, cue_mask_samples
from subvision.rendering.effects.composition import remove_text
from subvision.rendering.effects.references import Reference, cue_references
from subvision.rendering.effects.text_mask import cue_text_mask, generate_text_mask
from subvision.rendering.geometry import Roi, calculate_text_roi

logger = logging.getLogger(__name__)


class CueRegion(NamedTuple):
    """What hybrid does for a cue, the same on each of its frames."""

    roi: Roi
    # All zeros if no text was found: the band is blurred anyway.
    mask: np.ndarray
    references: tuple[Reference, ...]


def cue_work_area(
    roi: Roi,
    font_size_px: int,
    frames: tuple[int, int],
    fps: float,
    total_frames: int,
    busy: np.ndarray,
    read_frame: Callable[[int], np.ndarray | None],
) -> CueRegion:
    """Region, text mask and background frames hybrid uses on every frame of a cue. The render and the preview share it.

    ``busy`` marks the frames where the track shows a cue; ``read_frame`` returns a frame by its number.
    """
    start_f, end_f = frames
    clean_idxs = clean_frame_indexes(start_f, end_f, fps, total_frames, busy)
    clean_frames = [frame for frame in map(read_frame, clean_idxs) if frame is not None]
    samples: list[np.ndarray] = []
    sample_masks: list[np.ndarray] = []
    refined_masks: list[np.ndarray] = []
    # Only the sparse samples are decoded, rather than every frame of the cue.
    for idx in cue_mask_samples(start_f, end_f):
        frame = read_frame(idx)
        if frame is None:
            continue
        samples.append(frame)
        sample_masks.append(generate_text_mask(frame, roi, font_size_px))
        if clean_frames:
            refined_masks.append(generate_text_mask(frame, roi, font_size_px, clean_frames))
    work_roi, work_mask = cue_text_mask(sample_masks, roi, max(2, int(font_size_px * 0.2)), refined_masks)
    return CueRegion(work_roi, work_mask, cue_references(samples, clean_frames, work_roi, font_size_px, work_mask))


class InpaintEffect:
    """Hybrid inpaint + band blur. Masks are stabilised per cue; empty mask still blurs."""

    def __init__(self, blur_settings: BlurSettings) -> None:
        self.blur_settings = blur_settings
        self.frame_inpaint_map: dict[int, list[CueRegion]] = {}

    def prepare(
        self,
        subtitles: list[dict[str, Any]],
        width: int,
        height: int,
        fps: float,
        total_frames: int,
        video_path: str,
    ) -> None:
        self.frame_inpaint_map.clear()
        timeline = get_timeline(video_path)

        def read_frame(index: int) -> np.ndarray | None:
            # The shape of the stored frame turns off aspect correction: rendering uses stored pixels.
            extracted = extract_frame_cv2(video_path, timeline.frame_to_time(index) * fps, dar=width / height)
            return extracted[0] if extracted else None

        restorable = 0
        busy = np.zeros(max(total_frames, 1), dtype=bool)
        for sub in subtitles:
            if sub.get("text", "").strip():
                busy[slice(*cue_frame_range(sub, fps, total_frames))] = True

        for sub in subtitles:
            text = sub.get("text", "").strip()
            if not text:
                continue
            roi = calculate_text_roi(text, width, height, self.blur_settings, sub.get("box"))
            if roi[2] <= 0 or roi[3] <= 0:
                continue

            start_f, end_f = cue_frame_range(sub, fps, total_frames)
            if end_f <= start_f:
                continue
            region = cue_work_area(roi, self.blur_settings.font_size, (start_f, end_f), fps, total_frames, busy, read_frame)
            restorable += bool(region.references)

            for f_idx in covered_frames(sub, fps, total_frames):
                self.frame_inpaint_map.setdefault(f_idx, []).append(region)

        total_entries = sum(len(v) for v in self.frame_inpaint_map.values())
        logger.info(
            "InpaintEffect prepared %d frame-region entries across %d frames; %d cues can take the background from a frame nearby",
            total_entries,
            len(self.frame_inpaint_map),
            restorable,
        )

    def apply(self, frame: np.ndarray, frame_index: int) -> np.ndarray:
        for region in self.frame_inpaint_map.get(frame_index, ()):
            frame = remove_text(frame, region.roi, self.blur_settings, region.mask, grain_seed=frame_index, references=region.references)
        return frame
