import logging
from typing import Tuple, Dict, Any, Optional, List
import functools
import cv2
import numpy as np
from subvision.rendering.geometry import calculate_text_roi, compute_feather_inner_roi

logger = logging.getLogger(__name__)


@functools.lru_cache(maxsize=256)
def _get_cached_mask(bw: int, bh: int, eff_feather: int, inner_rx: int, inner_ry: int, inner_rw: int, inner_rh: int) -> np.ndarray:
    """Generate and cache inward feather mask within the green frame bounds."""
    if eff_feather < 1:
        return np.ones((bh, bw), dtype=np.float32)

    mask = np.zeros((bh, bw), dtype=np.float32)

    if inner_rw > 0 and inner_rh > 0:
        pt1_x, pt1_y = inner_rx, inner_ry
        pt2_x = min(bw, inner_rx + inner_rw)
        pt2_y = min(bh, inner_ry + inner_rh)
    else:
        inset = eff_feather // 2
        pt1_x = min(inset, bw // 2)
        pt1_y = min(inset, bh // 2)
        pt2_x = max(pt1_x + 1, bw - inset)
        pt2_y = max(pt1_y + 1, bh - inset)

    cv2.rectangle(mask, (pt1_x, pt1_y), (pt2_x, pt2_y), 1.0, -1)

    mask_ksize_val = eff_feather + (1 if eff_feather % 2 == 0 else 0)
    if mask_ksize_val % 2 == 0:
        mask_ksize_val += 1

    return cv2.GaussianBlur(mask, (mask_ksize_val, mask_ksize_val), 0)


def _inner_roi_relative(bx: int, by: int, bw: int, bh: int, inner_roi: Optional[Tuple[int, int, int, int]], eff_feather: int) -> Tuple[int, int, int, int]:
    if inner_roi is not None:
        ix, iy, iw, ih = inner_roi
        return max(0, ix - bx), max(0, iy - by), max(0, min(bw, iw)), max(0, min(bh, ih))
    inset = eff_feather // 2
    return inset, inset, max(1, bw - 2 * inset), max(1, bh - 2 * inset)


def _resolve_blend_mask(
    bx: int,
    by: int,
    bw: int,
    bh: int,
    feather: int,
    alpha: float,
    inner_roi: Optional[Tuple[int, int, int, int]],
    region_mask: Optional[np.ndarray],
) -> Optional[np.ndarray]:
    if region_mask is not None:
        mask = (region_mask.astype(np.float32) / 255.0) * alpha
        if mask.shape[:2] != (bh, bw):
            mask = cv2.resize(mask, (bw, bh), interpolation=cv2.INTER_LINEAR)
        return mask
    if feather > 0 or alpha < 1.0:
        safe_feather_w = int(bw * 0.45)
        safe_feather_h = int(bh * 0.45)
        eff_feather = min(feather, safe_feather_w, safe_feather_h)
        irx, iry, irw, irh = _inner_roi_relative(bx, by, bw, bh, inner_roi, eff_feather)
        return _get_cached_mask(bw, bh, eff_feather, irx, iry, irw, irh) * alpha
    return None


def _apply_blur(
    frame: np.ndarray,
    roi: Tuple[int, int, int, int],
    original_roi: np.ndarray,
    sigma: int,
    feather: int,
    alpha: float,
    inner_roi: Optional[Tuple[int, int, int, int]] = None,
    region_mask: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Box blur with cached masking.

    On the CPU on purpose: the zone is small, so uploading and downloading the
    whole frame costs more than the blur itself.
    """
    bx, by, bw, bh = roi
    roi_img = frame[by : by + bh, bx : bx + bw]

    if sigma > 0:
        k_size = sigma * 2 + 1
        processed_roi = cv2.boxFilter(roi_img, -1, (k_size, k_size))
        processed_roi = cv2.boxFilter(processed_roi, -1, (k_size, k_size))
        processed_roi = cv2.boxFilter(processed_roi, -1, (k_size, k_size))
    else:
        processed_roi = roi_img.copy()

    mask = _resolve_blend_mask(bx, by, bw, bh, feather, alpha, inner_roi, region_mask)
    if mask is not None:
        mask_3ch = cv2.merge([mask, mask, mask])
        original_float = original_roi.astype(np.float32)
        blur_float = processed_roi.astype(np.float32)
        blended = blur_float * mask_3ch + original_float * (1.0 - mask_3ch)
        frame[by : by + bh, bx : bx + bw] = blended.astype(np.uint8)
    else:
        frame[by : by + bh, bx : bx + bw] = processed_roi

    return frame


def apply_blur_to_frame(
    frame: np.ndarray,
    roi: Tuple[int, int, int, int],
    settings: Dict[str, Any],
    alpha: float = 1.0,
    inner_roi: Optional[Tuple[int, int, int, int]] = None,
    region_mask: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Entry point for applying blur. Optional region_mask limits blend to glyph/ring area."""
    bx, by, bw, bh = roi
    if bw <= 0 or bh <= 0 or alpha <= 0.0:
        return frame

    original_roi = frame[by : by + bh, bx : bx + bw].copy()

    sigma = int(settings.get("sigma", 5))
    feather = int(settings.get("feather", 30))

    if region_mask is None and inner_roi is None and feather > 0:
        inner_roi = compute_feather_inner_roi((bx, by, bw, bh), feather)

    return _apply_blur(frame, roi, original_roi, sigma, feather, alpha, inner_roi, region_mask)


class BlurEffect:
    """Applies temporal blur regions across frames."""

    def __init__(self, blur_settings: Dict[str, Any]) -> None:
        self.blur_settings = blur_settings
        self.frame_blur_map: Dict[int, List[Tuple[Tuple[int, int, int, int], Tuple[int, int, int, int]]]] = {}

    async def prepare(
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
            text_roi = calculate_text_roi(text, width, height, blur_dict)
            if text_roi[2] <= 0 or text_roi[3] <= 0:
                continue
            feather = int(blur_dict.get("feather", 30))
            inner_roi = compute_feather_inner_roi(text_roi, feather)
            start_f = max(0, int(sub["start"] * fps) - 1)
            end_f = min(total_frames + 5, int(sub["end"] * fps) + 1)
            for f_idx in range(start_f, end_f):
                if f_idx not in self.frame_blur_map:
                    self.frame_blur_map[f_idx] = []
                self.frame_blur_map[f_idx].append((text_roi, inner_roi))
                roi_count += 1
        logger.info("BlurEffect prepared: %d frame-region entries", roi_count)

    def apply(self, frame: np.ndarray, frame_index: int) -> np.ndarray:
        """Apply effects for the given frame index."""
        if frame_index not in self.frame_blur_map:
            return frame

        for text_roi, inner_roi in self.frame_blur_map[frame_index]:
            frame = apply_blur_to_frame(frame, text_roi, self.blur_settings, 1.0, inner_roi)
        return frame

    def get_debug_info(self) -> Dict[str, Any]:
        """Return debug metadata."""
        return {"blur_regions": len(self.frame_blur_map)}
