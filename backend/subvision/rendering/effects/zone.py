"""What the parts of the hybrid removal measure and share about the zone of a cue."""

from typing import NamedTuple

import cv2
import numpy as np

from subvision.rendering.geometry import Roi, expand_roi, hybrid_reach

# A pixel that differs less than this from the frame without the cue is background.
SAME_LEVEL = 10


class WorkArea(NamedTuple):
    """Region hybrid changes: the text zone with a margin for its seam."""

    roi: Roi
    # Text mask placed in the region.
    mask: np.ndarray
    pad_x: int
    pad_y: int


def odd_kernel_size(size: int, max_dim: int) -> int:
    k = min(size, max_dim if max_dim % 2 == 1 else max_dim - 1)
    if k < 3:
        return 3
    return k | 1


def mask_coverage(mask: np.ndarray) -> float:
    if mask.size == 0:
        return 0.0
    return float(cv2.countNonZero(mask)) / float(mask.size)


def expand_to_work_area(
    frame_shape: tuple[int, ...],
    roi: Roi,
    font_size_px: int,
    mask: np.ndarray,
) -> WorkArea | None:
    """The text zone with its margin and the mask placed in it, or None if nothing is left of it in the frame."""
    _, _, bw, bh = roi
    if bw <= 0 or bh <= 0:
        return None

    fh, fw = frame_shape[:2]
    # Expand so blur samples hair/bg above & below the green UI box; seam dissolves outside it.
    pad_x, pad_y = hybrid_reach(font_size_px)
    work_roi, (ox, oy) = expand_roi(roi, pad_x, pad_y, fw, fh)
    _, _, ww, wh = work_roi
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
    return WorkArea(work_roi, work_mask, pad_x, pad_y)


def noise_level(frame: np.ndarray, area: Roi) -> float | None:
    """Standard deviation of the noise right above and below the area, in 8-bit levels.

    None if the area leaves no room to measure it.
    """
    x, y, w, h = area
    block = 8
    levels: list[np.ndarray] = []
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
