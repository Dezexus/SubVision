"""Hybrid OpenCV inpainting for burned-in subtitle removal.

Contract: always hide the subtitle inside an active cue ROI.
Where the scene is the same as in a frame next to the cue, the background under the
text comes from that frame. Elsewhere clean TELEA fill is best-effort and band-limited
blur is the reliability floor.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from subvision.core.timeline import get_timeline
from subvision.core.video_io import extract_frame_cv2
from subvision.rendering.geometry import calculate_text_roi, expand_roi, hybrid_reach

logger = logging.getLogger(__name__)

# TELEA runs on a reduced copy: its cost grows with the area, and the band blur
# on top removes any detail the reduction loses.
_FILL_SCALE = 4

# Noise below this many 8-bit levels is not visible, and above the limit it is texture, not grain.
_GRAIN_MIN = 0.7
_GRAIN_MAX = 8.0

# Thresholds of the text mask, for an edge and for a stroke against its surroundings, in
# 8-bit levels: the lowest ones, and the highest that noise may raise them to.
_EDGE_LEVELS = (25.0, 90.0)
_STROKE_LEVELS = (12.0, 70.0)
# Deviations of the noise a threshold has to clear. Below 7 grain gets into the mask and,
# once the glyphs are closed, fills the zone; above it pale text on a noisy video is lost.
_LEVELS_PER_NOISE = 7.0

# A pixel that differs less than this from the frame without the cue is background.
_SAME_LEVEL = 10
# The scene counts as unchanged if at most this part of the area around the zone differs.
_MOVED_LIMIT = 0.2
# Less text than this left after the comparison: the other frame shows the same text.
_MIN_TEXT_COVERAGE = 0.15
# Clean frames are looked for this far from a cue: past fades and timing errors, within the scene.
_CLEAN_GAP_SEC = 0.15
_CLEAN_SEARCH_SEC = 1.0

# A frame next to a cue is kept as a JPEG of the zone: a film has thousands of cues.
# Full-resolution color, or thin colored details would come back with the wrong hue.
_REFERENCE_FORMAT = [cv2.IMWRITE_JPEG_QUALITY, 95, cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444]
# With this share of the text restored from one frame, the other one is not tried.
_ENOUGH_RESTORED = 0.9
# Smooth change of brightness since that frame, in levels, that is carried over to its pixels.
_LIGHT_DRIFT = 12.0
# The frame still shows the cue, half faded, if its pixels follow the text this closely.
_GHOST_CORRELATION = 0.3
# Share of the mask that has to differ from the frame for it to count as text.
_MIN_TEXT_SHARE = 0.03
# Share of the text that has to lie in an unchanged part of the scene for a sample to judge a frame.
_SAME_SCENE = 0.3

Reference = bytes


def _odd_kernel_size(size: int, max_dim: int) -> int:
    k = min(size, max_dim if max_dim % 2 == 1 else max_dim - 1)
    if k < 3:
        return 3
    return k | 1


def _text_band_mask(h: int, w: int, font_size_px: int, hint_mask: Optional[np.ndarray] = None) -> np.ndarray:
    """Hard horizontal band (~1.3×font) — kept for callers that need a binary mask."""
    band = np.zeros((h, w), dtype=np.uint8)
    half = max(4, int(font_size_px * 1.3 / 2))
    cy = _band_center_y(h, font_size_px, hint_mask)
    y0 = max(0, cy - half)
    y1 = min(h, cy + half + 1)
    band[y0:y1, :] = 255
    return band


def _background_mask(frame: np.ndarray, clean: np.ndarray, roi: Tuple[int, int, int, int], font_size_px: int) -> Optional[np.ndarray]:
    """Pixels of the ROI that look the same without the cue, or None if the scene has changed."""
    if clean.shape != frame.shape:
        return None
    (x, y, w, h), (ox, oy) = expand_roi(roi, 0, hybrid_reach(font_size_px)[1], frame.shape[1], frame.shape[0])
    # Averaging first keeps grain and compression noise from counting as a change.
    now, then = (cv2.blur(image[y : y + h, x : x + w], (3, 3)) for image in (frame, clean))
    changed = cv2.absdiff(now, then).max(axis=2) > _SAME_LEVEL
    around = np.ones((h, w), dtype=bool)
    around[oy : oy + roi[3], ox : ox + roi[2]] = False
    if not around.any() or changed[around].mean() > _MOVED_LIMIT:
        return None
    return ~changed[oy : oy + roi[3], ox : ox + roi[2]]


def _mask_thresholds(noise: Optional[float]) -> Tuple[float, float]:
    """Edge and stroke thresholds of the text mask for a noise deviation; None means unknown."""
    raised = (noise or 0.0) * _LEVELS_PER_NOISE
    return float(np.clip(raised, *_EDGE_LEVELS)), float(np.clip(raised, *_STROKE_LEVELS))


def generate_text_mask(
    frame: np.ndarray,
    roi: Tuple[int, int, int, int],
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

    edge_level, stroke_level = _mask_thresholds(_noise_level(frame, roi))
    grad_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    grad = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, grad_kernel)
    _, grad_mask = cv2.threshold(grad, edge_level, 255, cv2.THRESH_BINARY)

    stroke_k = _odd_kernel_size(max(5, int(font_size_px * 0.5)), min(bw, bh))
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
        if _mask_coverage(refined) >= _MIN_TEXT_COVERAGE:
            return refined
    return _close_glyphs(text_mask, font_size_px)


def _close_glyphs(strokes: np.ndarray, font_size_px: int) -> np.ndarray:
    """Fill the glyphs between their strokes and cover the halo around them."""
    smaller_side = min(strokes.shape[:2])
    fill_ksize = _odd_kernel_size(max(5, int(font_size_px * 0.5)), smaller_side)
    fill_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (fill_ksize, fill_ksize))
    closed = cv2.morphologyEx(strokes, cv2.MORPH_CLOSE, fill_kernel)

    # Strong dilate so dark drop-shadow / outline around white glyphs is covered.
    dilate_ksize = _odd_kernel_size(max(5, int(font_size_px * 0.4)), smaller_side)
    dilate_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilate_ksize, dilate_ksize))
    return cv2.dilate(closed, dilate_kernel, iterations=1, borderType=cv2.BORDER_CONSTANT, borderValue=0)


def tight_box_from_mask(
    mask: np.ndarray,
    roi: Tuple[int, int, int, int],
    pad: int,
    *,
    keep_height: bool = False,
) -> Tuple[Tuple[int, int, int, int], np.ndarray]:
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


def median_masks(masks: List[np.ndarray]) -> Optional[np.ndarray]:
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


def _mask_coverage(mask: np.ndarray) -> float:
    if mask.size == 0:
        return 0.0
    return float(cv2.countNonZero(mask)) / float(mask.size)


def _band_center_y(h: int, font_size_px: int, hint_mask: Optional[np.ndarray]) -> int:
    cy = h // 2
    if hint_mask is not None and hint_mask.size == h * hint_mask.shape[1] and hint_mask.any():
        row_density = (hint_mask > 0).sum(axis=1).astype(np.float32)
        if float(row_density.max()) > 0:
            k = _odd_kernel_size(max(5, font_size_px // 2), h)
            smooth = cv2.GaussianBlur(row_density.reshape(-1, 1), (1, k), 0).ravel()
            cy = int(np.argmax(smooth))
    return cy


def _cosine_falloff_1d(size: int, center: float, core_half: float, feather: float) -> np.ndarray:
    """1.0 inside core, cosine 1→0 over feather, 0 beyond."""
    coords = np.arange(size, dtype=np.float32)
    dist = np.abs(coords - center)
    alpha = np.zeros(size, dtype=np.float32)
    core = max(0.0, float(core_half))
    feather = max(1.0, float(feather))
    inside = dist <= core
    alpha[inside] = 1.0
    zone = (dist > core) & (dist <= core + feather)
    t = (dist[zone] - core) / feather
    alpha[zone] = 0.5 * (1.0 + np.cos(np.pi * t))
    return alpha


def _soft_roi_window(h: int, w: int, feather_y: int, feather_x: int) -> np.ndarray:
    """2D window that is ~1 in the interior and 0 at ROI borders (smooth edges)."""
    fy = max(1, min(int(feather_y), max(1, h // 2)))
    fx = max(1, min(int(feather_x), max(1, w // 2)))
    # Distance-from-edge ramps (0 at border → 1 after feather).
    y = np.arange(h, dtype=np.float32)
    x = np.arange(w, dtype=np.float32)
    top = np.clip(y / fy, 0.0, 1.0)
    bottom = np.clip((h - 1 - y) / fy, 0.0, 1.0)
    left = np.clip(x / fx, 0.0, 1.0)
    right = np.clip((w - 1 - x) / fx, 0.0, 1.0)

    # Smoothstep for gentler corners.
    def _smooth(t: np.ndarray) -> np.ndarray:
        return t * t * (3.0 - 2.0 * t)

    vy = _smooth(np.minimum(top, bottom))
    vx = _smooth(np.minimum(left, right))
    return vy[:, None] * vx[None, :]


def _band_blur_alpha(
    h: int,
    w: int,
    font_size_px: int,
    hint_mask: Optional[np.ndarray],
    *,
    pad_y: int,
) -> np.ndarray:
    """Soft alpha: narrow solid core + wide cosine falloff that reaches ~0 at crop borders."""
    cy = _band_center_y(h, font_size_px, hint_mask)
    core_half = max(2.0, font_size_px * 0.4)
    # Feather uses the expansion pad so opacity dies before the crop edge.
    feather_y = max(float(pad_y), font_size_px * 1.1, h * 0.35)
    max_half = max(2.0, (h - 1) * 0.49)
    if core_half + feather_y > max_half:
        feather_y = max(8.0, max_half * 0.72)
        core_half = max(1.0, max_half - feather_y)

    vert = _cosine_falloff_1d(h, float(cy), core_half, feather_y)
    alpha = np.broadcast_to(vert[:, None], (h, w)).copy()

    feather_x = max(10, int(font_size_px * 0.5), int(pad_y * 0.35))
    window = _soft_roi_window(h, w, feather_y=max(pad_y, int(feather_y)), feather_x=feather_x)
    return np.clip(alpha * window, 0.0, 1.0)


def _gaussian_blur_blend(
    crop: np.ndarray,
    alpha: np.ndarray,
    sigma: int,
) -> np.ndarray:
    """Blur crop with reflect border, then soft-blend by alpha (avoids hard ROI plate)."""
    sigma = max(1, int(sigma))
    k = _odd_kernel_size(sigma * 2 + 1, max(crop.shape[0], crop.shape[1]))
    blurred = cv2.GaussianBlur(crop, (k, k), sigmaX=float(sigma), borderType=cv2.BORDER_REFLECT_101)
    a = alpha.astype(np.float32)[..., None]
    out = blurred.astype(np.float32) * a + crop.astype(np.float32) * (1.0 - a)
    return np.clip(out, 0, 255).astype(np.uint8)


def _hybrid_work_area(
    frame_shape: Tuple[int, ...],
    roi: Tuple[int, int, int, int],
    font_size_px: int,
    mask: np.ndarray,
) -> Optional[Tuple[Tuple[int, int, int, int], np.ndarray, int, int]]:
    """Expanded region hybrid works on, the text mask placed in it, and its paddings."""
    bx, by, bw, bh = roi
    if bw <= 0 or bh <= 0:
        return None

    fh, fw = frame_shape[:2]
    # Expand so blur samples hair/bg above & below the green UI box; seam dissolves outside it.
    pad_x, pad_y = hybrid_reach(font_size_px)
    work_roi, (ox, oy) = expand_roi(roi, pad_x, pad_y, fw, fh)
    wx, wy, ww, wh = work_roi
    if ww <= 0 or wh <= 0:
        return None

    if mask.size == 0:
        mask = np.zeros((bh, bw), dtype=np.uint8)
    elif mask.shape[:2] != (bh, bw):
        mask = cv2.resize(mask, (bw, bh), interpolation=cv2.INTER_NEAREST)

    work_mask = np.zeros((wh, ww), dtype=np.uint8)
    y1 = min(wh, oy + bh)
    x1 = min(ww, ox + bw)
    if y1 > oy and x1 > ox:
        work_mask[oy:y1, ox:x1] = mask[: y1 - oy, : x1 - ox]
    return work_roi, work_mask, pad_x, pad_y


def _hybrid_glyph_alpha(work_mask: np.ndarray, font_size_px: int, pad_x: int, pad_y: int) -> np.ndarray:
    """Weight of the glyph fill (TELEA in hybrid)."""
    wh, ww = work_mask.shape[:2]
    blend_k = _odd_kernel_size(max(7, int(font_size_px * 0.35)), min(ww, wh))
    soft = cv2.GaussianBlur(work_mask, (blend_k, blend_k), 0, borderType=cv2.BORDER_CONSTANT).astype(np.float32) / 255.0
    soft = np.clip(soft * 1.2, 0.0, 1.0)
    # Keep inpaint away from expanded borders so we don't invent a plate edge.
    return soft * _soft_roi_window(wh, ww, feather_y=max(8, pad_y // 2), feather_x=max(6, pad_x // 2))


def _hybrid_band_alpha(work_mask: np.ndarray, font_size_px: int, pad_x: int, pad_y: int) -> np.ndarray:
    """Weight of the soft band over the whole text line (blur in hybrid)."""
    wh, ww = work_mask.shape[:2]
    has_mask = _mask_coverage(work_mask) > 0
    band_alpha = _band_blur_alpha(wh, ww, font_size_px, work_mask if has_mask else None, pad_y=pad_y)
    if has_mask:
        glyph = work_mask.astype(np.float32) / 255.0
        gk = _odd_kernel_size(max(9, int(font_size_px * 0.55)), min(ww, wh))
        glyph = cv2.GaussianBlur(glyph, (gk, gk), 0, borderType=cv2.BORDER_CONSTANT) * 0.85
        band_alpha = np.clip(np.maximum(band_alpha, glyph), 0.0, 1.0)
        band_alpha *= _soft_roi_window(wh, ww, feather_y=pad_y, feather_x=max(pad_x, 10))
    return band_alpha


def hybrid_blend_alpha(
    frame_shape: Tuple[int, ...],
    roi: Tuple[int, int, int, int],
    font_size_px: int,
    mask: np.ndarray,
) -> Optional[Tuple[Tuple[int, int, int, int], np.ndarray]]:
    """The region hybrid changes and how strongly it changes each pixel there, 0 to 1.

    Other removal modes use this to replace exactly what hybrid replaces.
    """
    area = _hybrid_work_area(frame_shape, roi, font_size_px, mask)
    if area is None:
        return None
    work_roi, work_mask, pad_x, pad_y = area
    alpha = np.zeros(work_mask.shape, dtype=np.float32)
    if _mask_coverage(work_mask) > 0.0:
        alpha = _hybrid_glyph_alpha(work_mask, font_size_px, pad_x, pad_y)
    band = _hybrid_band_alpha(work_mask, font_size_px, pad_x, pad_y)
    if float(band.max()) > 0.02:
        alpha = 1.0 - (1.0 - alpha) * (1.0 - band)
    return work_roi, alpha


def _telea_fill(crop: np.ndarray, mask: np.ndarray, radius: int) -> np.ndarray:
    """Background under the mask, reconstructed by TELEA on a reduced copy."""
    h, w = mask.shape[:2]
    size = (max(1, w // _FILL_SCALE), max(1, h // _FILL_SCALE))
    small = cv2.resize(crop, size, interpolation=cv2.INTER_AREA)
    # Any text in a reduced pixel masks it whole, so that no text color leaks into the fill.
    small_mask = (cv2.resize((mask > 0).astype(np.float32), size, interpolation=cv2.INTER_AREA) > 0).astype(np.uint8)
    filled = cv2.inpaint(small, small_mask, max(2, radius // _FILL_SCALE), cv2.INPAINT_TELEA)
    return cv2.resize(filled, (w, h), interpolation=cv2.INTER_LINEAR)


def _noise_level(frame: np.ndarray, area: Tuple[int, int, int, int]) -> Optional[float]:
    """Standard deviation of the noise right above and below the area, in 8-bit levels.

    None if the area leaves no room to measure it.
    """
    x, y, w, h = area
    block = 8
    levels: List[np.ndarray] = []
    for y0, y1 in ((max(0, y - 4 * block), y), (y + h, min(frame.shape[0], y + h + 4 * block))):
        rows, columns = (y1 - y0) // block, w // block
        if rows <= 0 or columns <= 0:
            continue
        gray = cv2.cvtColor(frame[y0:y1, x : x + w], cv2.COLOR_BGR2GRAY)
        # Immerkaer's operator: ignores gradients, answers unit noise with a deviation of 6.
        noise = cv2.filter2D(gray, cv2.CV_32F, np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], dtype=np.float32)) / 6.0
        blocks = noise[: rows * block, : columns * block].reshape(rows, block, columns, block)
        levels.append(np.sqrt((blocks**2).mean(axis=(1, 3))).ravel())
    if not levels:
        return None
    # The calmest blocks hold only noise; the others hold edges and texture too.
    return float(np.percentile(np.concatenate(levels), 25))


def _grain_level(frame: np.ndarray, area: Tuple[int, int, int, int]) -> float:
    """Grain to give back to the replaced pixels of the area."""
    return min(_GRAIN_MAX, _noise_level(frame, area) or 0.0)


def _add_grain(crop: np.ndarray, alpha: np.ndarray, level: float, seed: int) -> np.ndarray:
    """Give the replaced pixels the grain of their surroundings, so the zone does not look frozen."""
    if level < _GRAIN_MIN:
        return crop
    noise = np.random.default_rng(seed).standard_normal(alpha.shape, dtype=np.float32)
    # The original grain survives in proportion to 1 - alpha; add what is missing in variance.
    noise *= level * np.sqrt(1.0 - (1.0 - alpha) ** 2)
    return np.clip(np.rint(crop + noise[..., None]), 0, 255).astype(np.uint8)


def _local_mean(values: np.ndarray, known: np.ndarray, size: int) -> Tuple[np.ndarray, np.ndarray]:
    """Mean of the known pixels around each pixel, and whether there were enough of them."""
    weight = cv2.blur(known.astype(np.float32), (size, size))
    total = cv2.blur(values * (known if values.ndim == 2 else known[..., None]), (size, size))
    return total / np.maximum(weight if values.ndim == 2 else weight[..., None], 1e-3), weight > 0.05


def _same_level(noise: float) -> float:
    """Difference between two frames of one scene that noise alone does not reach, after a 3x3 average."""
    return max(float(_SAME_LEVEL), 2.0 * noise)


def _differs(crop: np.ndarray, other: np.ndarray, noise: float) -> np.ndarray:
    return cv2.absdiff(cv2.blur(crop, (3, 3)), cv2.blur(other, (3, 3))).max(axis=2) > _same_level(noise)


def _restore_from(
    crop: np.ndarray,
    reference: np.ndarray,
    work_mask: np.ndarray,
    font_size_px: int,
    noise: float,
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """Background of the crop taken from a frame without the cue, and how far to trust it, 0 to 1.

    Trust is None where nothing around the text has changed since that frame. It drops near
    pixels that have: something moved there, or text was left out of the mask.
    """
    known = work_mask == 0
    size = _odd_kernel_size(2 * font_size_px + 1, 10**6)
    drift, measured = _local_mean(crop - reference, known, size)
    drift = np.where(measured[..., None], drift, 0.0)
    restored = reference + np.clip(drift, -_LIGHT_DRIFT, _LIGHT_DRIFT)

    moved = (_differs(crop, restored, noise) & known).astype(np.uint8)
    # Single pixels are noise; a moving object or a letter is larger.
    moved = cv2.morphologyEx(moved, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    moved |= (np.abs(drift).max(axis=2) > _LIGHT_DRIFT).astype(np.uint8)
    if not moved.any():
        return restored, None
    # What moves beside the text most likely moves under it too.
    spread = cv2.dilate(moved, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    soft = _odd_kernel_size(font_size_px, 10**6)
    return restored, 1.0 - cv2.GaussianBlur(spread.astype(np.float32), (soft, soft), 0)


def _shows_ghost(crop: np.ndarray, reference: np.ndarray, glyphs: np.ndarray, known: np.ndarray, font_size_px: int) -> bool:
    """Whether the reference frame still shows the text of the crop, faded.

    Then its pixels differ from their surroundings the same way the text differs from them.
    """
    now, then = (cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) for image in (crop, reference))
    around, measured = _local_mean(then, known, _odd_kernel_size(2 * font_size_px + 1, 10**6))
    where = glyphs & measured
    if where.sum() < 16:
        return False
    stands_out, text = (then - around)[where], (now - then)[where]
    if stands_out.std() < 1e-3 or text.std() < 1e-3:
        return False
    return float(np.corrcoef(stands_out, text)[0, 1]) > _GHOST_CORRELATION


def _decode(reference: Reference, shape: Tuple[int, ...]) -> Optional[np.ndarray]:
    image = cv2.imdecode(np.frombuffer(reference, np.uint8), cv2.IMREAD_COLOR)
    return image.astype(np.float32) if image is not None and image.shape == shape else None


def cue_references(
    samples: Sequence[np.ndarray],
    clean_frames: Sequence[np.ndarray],
    roi: Tuple[int, int, int, int],
    font_size_px: int,
    mask: np.ndarray,
) -> Tuple[Reference, ...]:
    """Frames next to a cue to take its background from, as crops of the zone.

    A frame is kept only if a sample of the cue proves it: the same scene, with the text
    in the sample and no trace of it in the frame.
    """
    if not samples or _mask_coverage(mask) == 0.0:
        return ()
    area = _hybrid_work_area(samples[0].shape, roi, font_size_px, mask)
    if area is None:
        return ()
    (x, y, w, h), work_mask, _, _ = area
    text = work_mask > 0
    references = []
    for clean in clean_frames:
        if clean.shape != samples[0].shape:
            continue
        encoded = cv2.imencode(".jpg", clean[y : y + h, x : x + w], _REFERENCE_FORMAT)[1].tobytes()
        reference = _decode(encoded, (h, w, 3))
        if reference is None:
            continue
        proofs = []
        for frame in samples:
            crop = frame[y : y + h, x : x + w].astype(np.float32)
            noise = _noise_level(frame, (x, y, w, h)) or 0.0
            restored, trust = _restore_from(crop, reference, work_mask, font_size_px, noise)
            if trust is not None and trust[text].mean() < _SAME_SCENE:
                continue
            # Judged where the scene has not changed: elsewhere any difference may be motion.
            steady = text if trust is None else text & (trust > 0.5)
            glyphs = steady & _differs(crop, restored, noise)
            # Too few: the sample is from before the text appears, or the frame shows the same text.
            if glyphs.sum() >= _MIN_TEXT_SHARE * steady.sum():
                proofs.append(not _shows_ghost(crop, restored, glyphs, ~text, font_size_px))
        if proofs and all(proofs):
            references.append(encoded)
    return tuple(references)


def _apply_hybrid_inpaint(
    frame: np.ndarray,
    roi: Tuple[int, int, int, int],
    font_size_px: int,
    mask: Optional[np.ndarray] = None,
    *,
    apply_residual_blur: bool = True,
    blur_settings: Optional[Dict[str, Any]] = None,
    grain_seed: int = 0,
    references: Sequence[Reference] = (),
) -> np.ndarray:
    """Remove the text of a cue from the frame.

    The background comes from ``references``, frames next to the cue, where the scene is
    still the same. Elsewhere: inpaint glyphs, always apply soft band blur with expanded
    feather margin, then restore grain.
    """
    if mask is None:
        mask = generate_text_mask(frame, roi, font_size_px)
    area = _hybrid_work_area(frame.shape, roi, font_size_px, mask)
    if area is None:
        return frame
    (wx, wy, ww, wh), work_mask, pad_x, pad_y = area
    crop = frame[wy : wy + wh, wx : wx + ww]

    restored, trust = None, np.zeros((wh, ww), dtype=np.float32)
    if references and _mask_coverage(work_mask) > 0.0:
        glyph_alpha = _hybrid_glyph_alpha(work_mask, font_size_px, pad_x, pad_y)
        noise = _noise_level(frame, (wx, wy, ww, wh)) or 0.0
        best = 0.0
        for reference in references:
            image = _decode(reference, crop.shape)
            if image is None:
                continue
            candidate, candidate_trust = _restore_from(crop.astype(np.float32), image, work_mask, font_size_px, noise)
            if candidate_trust is None:
                restored, trust = candidate, None
                break
            share = float((candidate_trust * glyph_alpha).sum() / max(float(glyph_alpha.sum()), 1e-3))
            if share > best:
                best, restored, trust = share, candidate, candidate_trust
            if best >= _ENOUGH_RESTORED:
                break

    if restored is None:
        frame[wy : wy + wh, wx : wx + ww] = _hybrid_fill(frame, area, font_size_px, apply_residual_blur, blur_settings, grain_seed)
        return frame

    alpha = glyph_alpha[..., None]
    result = restored * alpha + crop * (1.0 - alpha)
    if trust is not None:
        fallback = _hybrid_fill(frame, area, font_size_px, apply_residual_blur, blur_settings, grain_seed)
        result = result * trust[..., None] + fallback * (1.0 - trust[..., None])
    frame[wy : wy + wh, wx : wx + ww] = np.clip(np.rint(result), 0, 255).astype(np.uint8)
    return frame


def _hybrid_fill(
    frame: np.ndarray,
    area: Tuple[Tuple[int, int, int, int], np.ndarray, int, int],
    font_size_px: int,
    apply_residual_blur: bool,
    blur_settings: Optional[Dict[str, Any]],
    grain_seed: int,
) -> np.ndarray:
    """The work area with glyphs inpainted, the soft band blurred and grain restored."""
    (wx, wy, ww, wh), work_mask, pad_x, pad_y = area
    crop = frame[wy : wy + wh, wx : wx + ww].copy()
    kept = np.ones((wh, ww), dtype=np.float32)

    # Layer A: TELEA when we have any usable stroke mask.
    if _mask_coverage(work_mask) > 0.0:
        inpainted = _telea_fill(crop, work_mask, max(3, int(font_size_px * 0.4)))
        glyph_alpha = _hybrid_glyph_alpha(work_mask, font_size_px, pad_x, pad_y)
        kept *= 1.0 - glyph_alpha
        soft_3 = glyph_alpha[..., None]
        crop = np.clip(
            inpainted.astype(np.float32) * soft_3 + crop.astype(np.float32) * (1.0 - soft_3),
            0,
            255,
        ).astype(np.uint8)

    # Layer B: soft band / glyph residual blur — Gaussian on expanded crop (reflect borders).
    if apply_residual_blur:
        settings = blur_settings or {}
        band_alpha = _hybrid_band_alpha(work_mask, font_size_px, pad_x, pad_y)
        if float(band_alpha.max()) > 0.02:
            sigma = max(10, int(settings.get("sigma", 15)), int(font_size_px * 0.55))
            crop = _gaussian_blur_blend(crop, band_alpha, sigma)
            kept *= 1.0 - band_alpha

    return _add_grain(crop, 1.0 - kept, _grain_level(frame, (wx, wy, ww, wh)), grain_seed)


def cue_mask_samples(start_f: int, end_f: int) -> List[int]:
    """Frames hybrid builds a cue's text mask from: up to five, spread over the cue."""
    span = end_f - start_f
    if span <= 1:
        return [start_f]
    n_samples = min(5, span)
    return sorted({start_f + int(round(i * (span - 1) / max(n_samples - 1, 1))) for i in range(n_samples)})


def clean_frame_indexes(start_f: int, end_f: int, fps: float, total_frames: int, busy: np.ndarray) -> List[int]:
    """The nearest frame before and after a cue where its track shows no cue."""
    gap = max(1, round(_CLEAN_GAP_SEC * fps))
    reach = max(gap, round(_CLEAN_SEARCH_SEC * fps))
    found = []
    for candidates in (
        range(start_f - gap, start_f - reach - 1, -1),
        range(end_f - 1 + gap, end_f + reach),
    ):
        index = next((i for i in candidates if 0 <= i < total_frames and not busy[i]), None)
        if index is not None:
            found.append(index)
    return found


def cue_text_mask(
    sample_masks: List[np.ndarray],
    roi: Tuple[int, int, int, int],
    pad: int,
    refined_masks: Optional[List[np.ndarray]] = None,
) -> Tuple[Tuple[int, int, int, int], np.ndarray]:
    """Stabilised text mask of a cue and the ROI tightened to it.

    An empty mask keeps the geometric ROI, so the cue still gets the band.
    ``refined_masks`` are the masks to use inside that ROI. They never narrow it: a word
    that was on screen before the cue is missing from them and still needs the band.
    """
    stable = median_masks(sample_masks)
    if stable is not None and _mask_coverage(stable) > 0.0:
        work_roi, work_mask = tight_box_from_mask(stable, roi, pad, keep_height=True)
        if work_roi[2] > 0 and work_roi[3] > 0:
            refined = median_masks(refined_masks or [])
            if refined is not None and _mask_coverage(refined) > 0.0:
                x, y = work_roi[0] - roi[0], work_roi[1] - roi[1]
                work_mask = refined[y : y + work_roi[3], x : x + work_roi[2]].copy()
            return work_roi, work_mask
    return roi, np.zeros((roi[3], roi[2]), dtype=np.uint8)


def cue_frame_range(cue: Dict[str, Any], fps: float, total_frames: int) -> Tuple[int, int]:
    """Frames hybrid changes for a cue with nominal times: one extra on each side."""
    return max(0, int(cue["start"] * fps) - 1), min(total_frames, int(cue["end"] * fps) + 1)


def cue_work_area(
    roi: Tuple[int, int, int, int],
    font_size_px: int,
    frames: Tuple[int, int],
    fps: float,
    total_frames: int,
    busy: np.ndarray,
    read_frame: Callable[[int], Optional[np.ndarray]],
) -> Tuple[Tuple[int, int, int, int], np.ndarray, Tuple[Reference, ...]]:
    """Region, text mask and background frames hybrid uses on every frame of a cue. The render and the preview share it.

    ``busy`` marks the frames where the track shows a cue; ``read_frame`` returns a frame by its number.
    """
    start_f, end_f = frames
    clean_idxs = clean_frame_indexes(start_f, end_f, fps, total_frames, busy)
    clean_frames = [frame for frame in map(read_frame, clean_idxs) if frame is not None]
    samples: List[np.ndarray] = []
    sample_masks: List[np.ndarray] = []
    refined_masks: List[np.ndarray] = []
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
    return work_roi, work_mask, cue_references(samples, clean_frames, work_roi, font_size_px, work_mask)


class InpaintEffect:
    """Hybrid inpaint + band blur. Masks are stabilised per cue; empty mask still blurs."""

    def __init__(self, blur_settings: Dict[str, Any]) -> None:
        self.blur_settings = blur_settings
        self.font_size_px = int(blur_settings.get("font_size", 21))
        # frame -> list of (roi, mask, background frames); mask may be all-zeros → band-blur only
        self.frame_inpaint_map: Dict[int, List[Tuple[Tuple[int, int, int, int], np.ndarray, Tuple[Reference, ...]]]] = {}

    def prepare(
        self,
        subtitles: List[Dict[str, Any]],
        width: int,
        height: int,
        fps: float,
        total_frames: int,
        video_path: str,
    ) -> None:
        if self.blur_settings.get("mode", "hybrid") != "hybrid":
            self.frame_inpaint_map.clear()
            return

        self.frame_inpaint_map.clear()
        timeline = get_timeline(video_path)

        def read_frame(index: int) -> Optional[np.ndarray]:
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
            region = cue_work_area(roi, self.font_size_px, (start_f, end_f), fps, total_frames, busy, read_frame)
            restorable += bool(region[2])

            for f_idx in range(start_f, end_f):
                if f_idx not in self.frame_inpaint_map:
                    self.frame_inpaint_map[f_idx] = []
                self.frame_inpaint_map[f_idx].append(region)

        total_entries = sum(len(v) for v in self.frame_inpaint_map.values())
        logger.info(
            "InpaintEffect prepared %d frame-region entries across %d frames; %d cues can take the background from a frame nearby",
            total_entries,
            len(self.frame_inpaint_map),
            restorable,
        )

    def apply(self, frame: np.ndarray, frame_index: int) -> np.ndarray:
        if frame_index not in self.frame_inpaint_map:
            return frame

        for roi, mask, references in self.frame_inpaint_map[frame_index]:
            frame = _apply_hybrid_inpaint(
                frame,
                roi,
                self.font_size_px,
                mask=mask,
                apply_residual_blur=True,
                blur_settings=self.blur_settings,
                grain_seed=frame_index,
                references=references,
            )
        return frame

    def get_debug_info(self) -> Dict[str, Any]:
        return {"inpaint_regions": len(self.frame_inpaint_map)}
