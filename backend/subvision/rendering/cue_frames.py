"""Which frames a cue is on and which ones are looked at for it."""

from typing import Any

import numpy as np


# Clean frames are looked for this far from a cue: past fades and timing errors, within the scene.
_CLEAN_GAP_SEC = 0.15
_CLEAN_SEARCH_SEC = 1.0

# The container may count a few frames less than it holds. Without a margin the last of them would keep their text.
_UNCOUNTED_FRAMES = 5


def cue_frame_range(cue: dict[str, Any], fps: float, total_frames: int) -> tuple[int, int]:
    """First frame of a cue with nominal times and the one after its last: one extra on each side."""
    return max(0, int(cue["start"] * fps) - 1), min(total_frames, int(cue["end"] * fps) + 1)


def covered_frames(cue: dict[str, Any], fps: float, total_frames: int) -> range:
    """Frames to remove the cue from: its range, and past the counted end of the video if the cue goes on there."""
    return range(*cue_frame_range(cue, fps, total_frames + _UNCOUNTED_FRAMES))


def cue_mask_samples(start_f: int, end_f: int) -> list[int]:
    """Frames hybrid builds a cue's text mask from: up to five, spread over the cue."""
    span = end_f - start_f
    if span <= 1:
        return [start_f]
    n_samples = min(5, span)
    return sorted({start_f + int(round(i * (span - 1) / max(n_samples - 1, 1))) for i in range(n_samples)})


def clean_frame_indexes(start_f: int, end_f: int, fps: float, total_frames: int, busy: np.ndarray) -> list[int]:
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
