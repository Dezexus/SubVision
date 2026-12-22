"""Frames next to a cue that show the background under its text."""

from collections.abc import Sequence

import cv2
import numpy as np

from subvision.rendering.effects.zone import SAME_LEVEL, expand_to_work_area, mask_coverage, noise_level, odd_kernel_size
from subvision.rendering.geometry import Roi


# A frame next to a cue is kept as a JPEG of the zone: a film has thousands of cues.
# Full-resolution color, or thin colored details would come back with the wrong hue.
_REFERENCE_FORMAT = [cv2.IMWRITE_JPEG_QUALITY, 95, cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444]
# Smooth change of brightness since that frame, in levels, that is carried over to its pixels.
_LIGHT_DRIFT = 12.0
# The frame still shows the cue, half faded, if its pixels follow the text this closely.
_GHOST_CORRELATION = 0.3
# Share of the mask that has to differ from the frame for it to count as text.
_MIN_TEXT_SHARE = 0.03
# Share of the text that has to lie in an unchanged part of the scene for a sample to judge a frame.
_SAME_SCENE = 0.3

Reference = bytes


def _local_mean(values: np.ndarray, known: np.ndarray, size: int) -> tuple[np.ndarray, np.ndarray]:
    """Mean of the known pixels around each pixel, and whether there were enough of them."""
    weight = cv2.blur(known.astype(np.float32), (size, size))
    total = cv2.blur(values * (known if values.ndim == 2 else known[..., None]), (size, size))
    return total / np.maximum(weight if values.ndim == 2 else weight[..., None], 1e-3), weight > 0.05


def _same_level(noise: float) -> float:
    """Difference between two frames of one scene that noise alone does not reach, after a 3x3 average."""
    return max(float(SAME_LEVEL), 2.0 * noise)


def _differs(crop: np.ndarray, other: np.ndarray, noise: float) -> np.ndarray:
    return cv2.absdiff(cv2.blur(crop, (3, 3)), cv2.blur(other, (3, 3))).max(axis=2) > _same_level(noise)


def restore_from(
    crop: np.ndarray,
    reference: np.ndarray,
    work_mask: np.ndarray,
    font_size_px: int,
    noise: float,
) -> tuple[np.ndarray, np.ndarray | None]:
    """Background of the crop taken from a frame without the cue, and how far to trust it, 0 to 1.

    Trust is None where nothing around the text has changed since that frame. It drops near
    pixels that have: something moved there, or text was left out of the mask.
    """
    known = work_mask == 0
    size = odd_kernel_size(2 * font_size_px + 1, 10**6)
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
    soft = odd_kernel_size(font_size_px, 10**6)
    return restored, 1.0 - cv2.GaussianBlur(spread.astype(np.float32), (soft, soft), 0)


def _shows_ghost(crop: np.ndarray, reference: np.ndarray, glyphs: np.ndarray, known: np.ndarray, font_size_px: int) -> bool:
    """Whether the reference frame still shows the text of the crop, faded.

    Then its pixels differ from their surroundings the same way the text differs from them.
    """
    now, then = (cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) for image in (crop, reference))
    around, measured = _local_mean(then, known, odd_kernel_size(2 * font_size_px + 1, 10**6))
    where = glyphs & measured
    if where.sum() < 16:
        return False
    stands_out, text = (then - around)[where], (now - then)[where]
    if stands_out.std() < 1e-3 or text.std() < 1e-3:
        return False
    return float(np.corrcoef(stands_out, text)[0, 1]) > _GHOST_CORRELATION


def decode_reference(reference: Reference, shape: tuple[int, ...]) -> np.ndarray | None:
    image = cv2.imdecode(np.frombuffer(reference, np.uint8), cv2.IMREAD_COLOR)
    return image.astype(np.float32) if image is not None and image.shape == shape else None


def cue_references(
    samples: Sequence[np.ndarray],
    clean_frames: Sequence[np.ndarray],
    roi: Roi,
    font_size_px: int,
    mask: np.ndarray,
) -> tuple[Reference, ...]:
    """Frames next to a cue to take its background from, as crops of the zone.

    A frame is kept only if a sample of the cue proves it: the same scene, with the text
    in the sample and no trace of it in the frame.
    """
    if not samples or mask_coverage(mask) == 0.0:
        return ()
    area = expand_to_work_area(samples[0].shape, roi, font_size_px, mask)
    if area is None:
        return ()
    (x, y, w, h), work_mask, _, _ = area
    text = work_mask > 0
    references = []
    for clean in clean_frames:
        if clean.shape != samples[0].shape:
            continue
        encoded = cv2.imencode(".jpg", clean[y : y + h, x : x + w], _REFERENCE_FORMAT)[1].tobytes()
        reference = decode_reference(encoded, (h, w, 3))
        if reference is None:
            continue
        proofs = []
        for frame in samples:
            crop = frame[y : y + h, x : x + w].astype(np.float32)
            noise = noise_level(frame, (x, y, w, h)) or 0.0
            restored, trust = restore_from(crop, reference, work_mask, font_size_px, noise)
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
