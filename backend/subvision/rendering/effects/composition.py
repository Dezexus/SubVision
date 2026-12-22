"""Drawing the background over the text of a cue."""

from collections.abc import Sequence

import cv2
import numpy as np

from subvision.domain.models import BlurSettings
from subvision.rendering.effects.references import Reference, decode_reference, restore_from
from subvision.rendering.effects.text_mask import generate_text_mask
from subvision.rendering.effects.zone import WorkArea, expand_to_work_area, mask_coverage, noise_level, odd_kernel_size
from subvision.rendering.geometry import Roi


# TELEA runs on a reduced copy: its cost grows with the area, and the band blur
# on top removes any detail the reduction loses.
_FILL_SCALE = 4

# Noise below this many 8-bit levels is not visible, and above the limit it is texture, not grain.
_GRAIN_MIN = 0.7
_GRAIN_MAX = 8.0

# With this share of the text restored from one frame, the other one is not tried.
_ENOUGH_RESTORED = 0.9


def remove_text(
    frame: np.ndarray,
    roi: Roi,
    settings: BlurSettings,
    mask: np.ndarray | None = None,
    *,
    grain_seed: int = 0,
    references: Sequence[Reference] = (),
) -> np.ndarray:
    """Remove the text of a cue from the frame.

    The background comes from ``references``, frames next to the cue, where the scene is
    still the same. Elsewhere: inpaint glyphs, always apply soft band blur with expanded
    feather margin, then restore grain.
    """
    font_size_px = settings.font_size
    if mask is None:
        mask = generate_text_mask(frame, roi, font_size_px)
    area = expand_to_work_area(frame.shape, roi, font_size_px, mask)
    if area is None:
        return frame
    (wx, wy, ww, wh), work_mask, pad_x, pad_y = area
    crop = frame[wy : wy + wh, wx : wx + ww]

    restored, trust = None, np.zeros((wh, ww), dtype=np.float32)
    if references and mask_coverage(work_mask) > 0.0:
        glyph_alpha = _glyph_alpha(work_mask, font_size_px, pad_x, pad_y)
        noise = noise_level(frame, (wx, wy, ww, wh)) or 0.0
        best = 0.0
        for reference in references:
            image = decode_reference(reference, crop.shape)
            if image is None:
                continue
            candidate, candidate_trust = restore_from(crop.astype(np.float32), image, work_mask, font_size_px, noise)
            if candidate_trust is None:
                restored, trust = candidate, None
                break
            share = float((candidate_trust * glyph_alpha).sum() / max(float(glyph_alpha.sum()), 1e-3))
            if share > best:
                best, restored, trust = share, candidate, candidate_trust
            if best >= _ENOUGH_RESTORED:
                break

    if restored is None:
        frame[wy : wy + wh, wx : wx + ww] = _fill_background(frame, area, settings, grain_seed)
        return frame

    alpha = glyph_alpha[..., None]
    result = restored * alpha + crop * (1.0 - alpha)
    if trust is not None:
        fallback = _fill_background(frame, area, settings, grain_seed)
        result = result * trust[..., None] + fallback * (1.0 - trust[..., None])
    frame[wy : wy + wh, wx : wx + ww] = np.clip(np.rint(result), 0, 255).astype(np.uint8)
    return frame


def _fill_background(
    frame: np.ndarray,
    area: WorkArea,
    settings: BlurSettings,
    grain_seed: int,
) -> np.ndarray:
    """The work area with glyphs inpainted, the soft band blurred and grain restored."""
    (wx, wy, ww, wh), work_mask, pad_x, pad_y = area
    font_size_px = settings.font_size
    crop = frame[wy : wy + wh, wx : wx + ww].copy()
    kept = np.ones((wh, ww), dtype=np.float32)

    # Layer A: TELEA when we have any usable stroke mask.
    if mask_coverage(work_mask) > 0.0:
        inpainted = _telea_fill(crop, work_mask, max(3, int(font_size_px * 0.4)))
        glyph_alpha = _glyph_alpha(work_mask, font_size_px, pad_x, pad_y)
        kept *= 1.0 - glyph_alpha
        soft_3 = glyph_alpha[..., None]
        crop = np.clip(
            inpainted.astype(np.float32) * soft_3 + crop.astype(np.float32) * (1.0 - soft_3),
            0,
            255,
        ).astype(np.uint8)

    # Layer B: soft band / glyph residual blur — Gaussian on expanded crop (reflect borders).
    band_alpha = _band_alpha(work_mask, font_size_px, pad_x, pad_y)
    if float(band_alpha.max()) > 0.02:
        sigma = max(10, settings.sigma, int(font_size_px * 0.55))
        crop = _gaussian_blur_blend(crop, band_alpha, sigma)
        kept *= 1.0 - band_alpha

    return _add_grain(crop, 1.0 - kept, _grain_level(frame, (wx, wy, ww, wh)), grain_seed)


def _telea_fill(crop: np.ndarray, mask: np.ndarray, radius: int) -> np.ndarray:
    """Background under the mask, reconstructed by TELEA on a reduced copy."""
    h, w = mask.shape[:2]
    size = (max(1, w // _FILL_SCALE), max(1, h // _FILL_SCALE))
    small = cv2.resize(crop, size, interpolation=cv2.INTER_AREA)
    # Any text in a reduced pixel masks it whole, so that no text color leaks into the fill.
    small_mask = (cv2.resize((mask > 0).astype(np.float32), size, interpolation=cv2.INTER_AREA) > 0).astype(np.uint8)
    filled = cv2.inpaint(small, small_mask, max(2, radius // _FILL_SCALE), cv2.INPAINT_TELEA)
    return cv2.resize(filled, (w, h), interpolation=cv2.INTER_LINEAR)


def _glyph_alpha(work_mask: np.ndarray, font_size_px: int, pad_x: int, pad_y: int) -> np.ndarray:
    """Weight of the glyph fill (TELEA in hybrid)."""
    wh, ww = work_mask.shape[:2]
    blend_k = odd_kernel_size(max(7, int(font_size_px * 0.35)), min(ww, wh))
    soft = cv2.GaussianBlur(work_mask, (blend_k, blend_k), 0, borderType=cv2.BORDER_CONSTANT).astype(np.float32) / 255.0
    soft = np.clip(soft * 1.2, 0.0, 1.0)
    # Keep inpaint away from expanded borders so we don't invent a plate edge.
    return soft * _soft_roi_window(wh, ww, feather_y=max(8, pad_y // 2), feather_x=max(6, pad_x // 2))


def _band_alpha(work_mask: np.ndarray, font_size_px: int, pad_x: int, pad_y: int) -> np.ndarray:
    """Weight of the soft band over the whole text line (blur in hybrid)."""
    wh, ww = work_mask.shape[:2]
    has_mask = mask_coverage(work_mask) > 0
    band_alpha = _band_blur_alpha(wh, ww, font_size_px, work_mask if has_mask else None, pad_y=pad_y)
    if has_mask:
        glyph = work_mask.astype(np.float32) / 255.0
        gk = odd_kernel_size(max(9, int(font_size_px * 0.55)), min(ww, wh))
        glyph = cv2.GaussianBlur(glyph, (gk, gk), 0, borderType=cv2.BORDER_CONSTANT) * 0.85
        band_alpha = np.clip(np.maximum(band_alpha, glyph), 0.0, 1.0)
        band_alpha *= _soft_roi_window(wh, ww, feather_y=pad_y, feather_x=max(pad_x, 10))
    return band_alpha


def _band_blur_alpha(
    h: int,
    w: int,
    font_size_px: int,
    hint_mask: np.ndarray | None,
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


def _band_center_y(h: int, font_size_px: int, hint_mask: np.ndarray | None) -> int:
    cy = h // 2
    if hint_mask is not None and hint_mask.size == h * hint_mask.shape[1] and hint_mask.any():
        row_density = (hint_mask > 0).sum(axis=1).astype(np.float32)
        if float(row_density.max()) > 0:
            k = odd_kernel_size(max(5, font_size_px // 2), h)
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


def _gaussian_blur_blend(
    crop: np.ndarray,
    alpha: np.ndarray,
    sigma: int,
) -> np.ndarray:
    """Blur crop with reflect border, then soft-blend by alpha (avoids hard ROI plate)."""
    sigma = max(1, int(sigma))
    k = odd_kernel_size(sigma * 2 + 1, max(crop.shape[0], crop.shape[1]))
    blurred = cv2.GaussianBlur(crop, (k, k), sigmaX=float(sigma), borderType=cv2.BORDER_REFLECT_101)
    a = alpha.astype(np.float32)[..., None]
    out = blurred.astype(np.float32) * a + crop.astype(np.float32) * (1.0 - a)
    return np.clip(out, 0, 255).astype(np.uint8)


def _grain_level(frame: np.ndarray, area: Roi) -> float:
    """Grain to give back to the replaced pixels of the area."""
    return min(_GRAIN_MAX, noise_level(frame, area) or 0.0)


def _add_grain(crop: np.ndarray, alpha: np.ndarray, level: float, seed: int) -> np.ndarray:
    """Give the replaced pixels the grain of their surroundings, so the zone does not look frozen."""
    if level < _GRAIN_MIN:
        return crop
    noise = np.random.default_rng(seed).standard_normal(alpha.shape, dtype=np.float32)
    # The original grain survives in proportion to 1 - alpha; add what is missing in variance.
    noise *= level * np.sqrt(1.0 - (1.0 - alpha) ** 2)
    return np.clip(np.rint(crop + noise[..., None]), 0, 255).astype(np.uint8)
