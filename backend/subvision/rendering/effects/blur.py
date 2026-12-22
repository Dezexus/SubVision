import functools
import logging
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np

from subvision.rendering.geometry import calculate_text_roi, effect_reach, expand_roi

logger = logging.getLogger(__name__)


@functools.lru_cache(maxsize=256)
def _feather_mask(width: int, height: int, ox: int, oy: int, bw: int, bh: int, feather: int) -> np.ndarray:
    """Weight of the blur: 1 over the whole text zone, fading to 0 over ``feather`` pixels outside it.

    The fade is outside on purpose: inside, it would leave the text edges sharp.
    """
    x = np.arange(width, dtype=np.float32)
    y = np.arange(height, dtype=np.float32)
    dx = np.maximum(np.maximum(ox - x, x - (ox + bw - 1)), 0)
    dy = np.maximum(np.maximum(oy - y, y - (oy + bh - 1)), 0)
    t = np.clip(1.0 - np.hypot(dx[None, :], dy[:, None]) / max(feather, 1), 0.0, 1.0)
    mask = (t * t * (3.0 - 2.0 * t))[..., None]
    mask.setflags(write=False)
    return mask


def apply_blur_to_frame(frame: np.ndarray, roi: Tuple[int, int, int, int], settings: Dict[str, Any]) -> np.ndarray:
    """Blur the text zone in place.

    On the CPU on purpose: the zone is small, so uploading and downloading the
    whole frame costs more than the blur itself.
    """
    _, _, bw, bh = roi
    sigma = int(settings.get("sigma", 15))
    if bw <= 0 or bh <= 0 or sigma <= 0:
        return frame

    feather, _ = effect_reach({**settings, "mode": "blur"})
    (x, y, w, h), (ox, oy) = expand_roi(roi, feather, feather, frame.shape[1], frame.shape[0])
    original = frame[y : y + h, x : x + w]
    k_size = sigma * 2 + 1
    blurred = original
    for _ in range(3):
        blurred = cv2.boxFilter(blurred, -1, (k_size, k_size))

    mask = _feather_mask(w, h, ox, oy, bw, bh, feather)
    blended = blurred.astype(np.float32) * mask + original.astype(np.float32) * (1.0 - mask)
    frame[y : y + h, x : x + w] = np.rint(blended).astype(np.uint8)
    return frame


class BlurEffect:
    """Applies temporal blur regions across frames."""

    def __init__(self, blur_settings: Dict[str, Any]) -> None:
        self.blur_settings = blur_settings
        self.frame_blur_map: Dict[int, List[Tuple[int, int, int, int]]] = {}

    def prepare(
        self,
        subtitles: list[dict[str, Any]],
        width: int,
        height: int,
        fps: float,
        total_frames: int,
        video_path: str,
    ) -> None:
        """Pre-calculate blur zones."""
        self.frame_blur_map.clear()
        blur_dict = self.blur_settings
        roi_count = 0
        for sub in subtitles:
            text = sub.get("text", "").strip()
            if not text:
                continue
            text_roi = calculate_text_roi(text, width, height, blur_dict, sub.get("box"))
            if text_roi[2] <= 0 or text_roi[3] <= 0:
                continue
            start_f = max(0, int(sub["start"] * fps) - 1)
            end_f = min(total_frames + 5, int(sub["end"] * fps) + 1)
            for f_idx in range(start_f, end_f):
                if f_idx not in self.frame_blur_map:
                    self.frame_blur_map[f_idx] = []
                self.frame_blur_map[f_idx].append(text_roi)
                roi_count += 1
        logger.info("BlurEffect prepared: %d frame-region entries", roi_count)

    def apply(self, frame: np.ndarray, frame_index: int) -> np.ndarray:
        """Apply effects for the given frame index."""
        if frame_index not in self.frame_blur_map:
            return frame

        for text_roi in self.frame_blur_map[frame_index]:
            frame = apply_blur_to_frame(frame, text_roi, self.blur_settings)
        return frame

    def get_debug_info(self) -> Dict[str, Any]:
        """Return debug metadata."""
        return {"blur_regions": len(self.frame_blur_map)}
