"""Which pixels of a cue's zone are text."""

from collections.abc import Sequence

import cv2
import numpy as np

from subvision.rendering.effects.zone import SAME_LEVEL, mask_coverage, noise_level, odd_kernel_size
from subvision.rendering.geometry import Roi, expand_roi, hybrid_reach


# Thresholds of the text mask, for an edge and for a stroke against its surroundings, in
# 8-bit levels: the lowest ones, and the highest that noise may raise them to.
_EDGE_LEVELS = (25.0, 90.0)
_STROKE_LEVELS = (12.0, 70.0)
# Deviations of the noise a threshold has to clear. Below 7 grain gets into the mask and,
# once the glyphs are closed, fills the zone; above it pale text on a noisy video is lost.
_LEVELS_PER_NOISE = 7.0

# The scene counts as unchanged if at most this part of the area around the zone differs.
_MOVED_LIMIT = 0.2
# Less text than this left after the comparison: the other frame shows the same text.
_MIN_TEXT_COVERAGE = 0.15


def _background_mask(frame: np.ndarray, clean: np.ndarray, roi: Roi, font_size_px: int) -> np.ndarray | None:
    """Pixels of the ROI that look the same without the cue, or None if the scene has changed."""
    if clean.shape != frame.shape:
        return None
    (x, y, w, h), (ox, oy) = expand_roi(roi, 0, hybrid_reach(font_size_px)[1], frame.shape[1], frame.shape[0])
    # Averaging first keeps grain and compression noise from counting as a change.
    now, then = (cv2.blur(image[y : y + h, x : x + w], (3, 3)) for image in (frame, clean))
    changed = cv2.absdiff(now, then).max(axis=2) > SAME_LEVEL
    around = np.ones((h, w), dtype=bool)
    around[oy : oy + roi[3], ox : ox + roi[2]] = False
    if not around.any() or changed[around].mean() > _MOVED_LIMIT:
        return None
    return ~changed[oy : oy + roi[3], ox : ox + roi[2]]


def _mask_thresholds(noise: float | None) -> tuple[float, float]:
    """Edge and stroke thresholds of the text mask for a noise deviation; None means unknown."""
    raised = (noise or 0.0) * _LEVELS_PER_NOISE
    return float(np.clip(raised, *_EDGE_LEVELS)), float(np.clip(raised, *_STROKE_LEVELS))


def generate_text_mask(
    frame: np.ndarray,
    roi: Roi,
    font_size_px: int,
    clean_frames: Sequence[np.ndarray] = (),
) -> np.ndarray:
    """Binary mask for subtitle glyphs + outline inside ROI.

    Core of the original hybrid method (gradient threshold), plus tophat /
    blackhat so white fills and dark drop-shadows are both covered. Strong dilate
    closes the outline halo.

    ``clean_frames`` are frames without the cue. Where the scene is the same as in
    all usable ones, details of the background are left out of the mask.
    """
    bx, by, bw, bh = roi
    if bw <= 0 or bh <= 0:
        return np.zeros((0, 0), dtype=np.uint8)

    roi_inner = frame[by : by + bh, bx : bx + bw]
    gray = cv2.cvtColor(roi_inner, cv2.COLOR_BGR2GRAY)

    edge_level, stroke_level = _mask_thresholds(noise_level(frame, roi))
    grad_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    grad = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, grad_kernel)
    _, grad_mask = cv2.threshold(grad, edge_level, 255, cv2.THRESH_BINARY)

    stroke_k = odd_kernel_size(max(5, int(font_size_px * 0.5)), min(bw, bh))
    stroke_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (stroke_k, stroke_k))
    blackhat = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, stroke_kernel)
    tophat = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, stroke_kernel)
    _, dark = cv2.threshold(blackhat, stroke_level, 255, cv2.THRESH_BINARY)
    _, bright = cv2.threshold(tophat, stroke_level, 255, cv2.THRESH_BINARY)

    text_mask = cv2.bitwise_or(grad_mask, cv2.bitwise_or(dark, bright))

    backgrounds = [_background_mask(frame, clean, roi, font_size_px) for clean in clean_frames]
    usable = [background for background in backgrounds if background is not None]
    if usable:
        text_only = np.where(np.logical_and.reduce(usable), 0, text_mask).astype(np.uint8)
        refined = _close_glyphs(text_only, font_size_px)
        if mask_coverage(refined) >= _MIN_TEXT_COVERAGE:
            return refined
    return _close_glyphs(text_mask, font_size_px)


def _close_glyphs(strokes: np.ndarray, font_size_px: int) -> np.ndarray:
    """Fill the glyphs between their strokes and cover the halo around them."""
    smaller_side = min(strokes.shape[:2])
    fill_ksize = odd_kernel_size(max(5, int(font_size_px * 0.5)), smaller_side)
    fill_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (fill_ksize, fill_ksize))
    closed = cv2.morphologyEx(strokes, cv2.MORPH_CLOSE, fill_kernel)

    # Strong dilate so dark drop-shadow / outline around white glyphs is covered.
    dilate_ksize = odd_kernel_size(max(5, int(font_size_px * 0.4)), smaller_side)
    dilate_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilate_ksize, dilate_ksize))
    return cv2.dilate(closed, dilate_kernel, iterations=1, borderType=cv2.BORDER_CONSTANT, borderValue=0)


def tight_box_from_mask(
    mask: np.ndarray,
    roi: Roi,
    pad: int,
    *,
    keep_height: bool = False,
) -> tuple[Roi, np.ndarray]:
    """Shrink ROI to mask bbox (+pad) when mask is non-empty; else keep full ROI.

    keep_height=True: tighten only horizontally so vertical feather still has room
    inside the geometric text ROI (avoids a hard rectangular strip).
    """
    bx, by, bw, bh = roi
    if mask.size == 0 or bw <= 0 or bh <= 0:
        return roi, mask if mask.size else np.zeros((max(bh, 0), max(bw, 0)), dtype=np.uint8)

    ys, xs = np.where(mask > 0)
    if len(xs) == 0:
        return roi, mask

    x0 = max(0, int(xs.min()) - pad)
    x1 = min(bw, int(xs.max()) + 1 + pad)
    if keep_height:
        y0, y1 = 0, bh
    else:
        y0 = max(0, int(ys.min()) - pad)
        y1 = min(bh, int(ys.max()) + 1 + pad)
    if x1 <= x0 or y1 <= y0:
        return roi, mask

    cropped = mask[y0:y1, x0:x1].copy()
    abs_roi = (bx + x0, by + y0, x1 - x0, y1 - y0)
    return abs_roi, cropped


def median_masks(masks: list[np.ndarray]) -> np.ndarray | None:
    """Pixel-wise median of binary masks (stabilises cue-local flicker)."""
    valid = [m for m in masks if m is not None and m.size > 0]
    if not valid:
        return None
    if len(valid) == 1:
        return valid[0]
    h = min(m.shape[0] for m in valid)
    w = min(m.shape[1] for m in valid)
    stack = np.stack([m[:h, :w] for m in valid], axis=0).astype(np.float32)
    med = np.median(stack, axis=0)
    return (med >= 127).astype(np.uint8) * 255


def cue_text_mask(
    sample_masks: list[np.ndarray],
    roi: Roi,
    pad: int,
    refined_masks: list[np.ndarray] | None = None,
) -> tuple[Roi, np.ndarray]:
    """Stabilised text mask of a cue and the ROI tightened to it.

    An empty mask keeps the geometric ROI, so the cue still gets the band.
    ``refined_masks`` are the masks to use inside that ROI. They never narrow it: a word
    that was on screen before the cue is missing from them and still needs the band.
    """
    stable = median_masks(sample_masks)
    if stable is not None and mask_coverage(stable) > 0.0:
        work_roi, work_mask = tight_box_from_mask(stable, roi, pad, keep_height=True)
        if work_roi[2] > 0 and work_roi[3] > 0:
            refined = median_masks(refined_masks or [])
            if refined is not None and mask_coverage(refined) > 0.0:
                x, y = work_roi[0] - roi[0], work_roi[1] - roi[1]
                work_mask = refined[y : y + work_roi[3], x : x + work_roi[2]].copy()
            return work_roi, work_mask
    return roi, np.zeros((roi[3], roi[2]), dtype=np.uint8)
