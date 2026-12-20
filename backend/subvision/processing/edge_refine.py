"""Frame-accurate subtitle boundary refinement via per-frame OCR in a local window."""

from __future__ import annotations

import logging
from typing import Any, Callable

from subvision.processing.ocr_engine import OCR_BATCH, PaddleWrapper
from subvision.processing.text_utils import is_similar, normalize_text
from subvision.processing.video_reader import VideoProvider

logger = logging.getLogger(__name__)

SubtitleItem = dict[str, Any]
PresenceFn = Callable[[str, str], bool]


def text_matches_cue(ocr_text: str, cue_text: str, threshold: float = 0.55) -> bool:
    """Whether an OCR hit belongs to the given cue (presence test)."""
    a = normalize_text(ocr_text)
    b = normalize_text(cue_text)
    if not a or not b:
        return False
    if is_similar(a, b, threshold):
        return True
    if a in b or b in a:
        return True
    # Short cues: require stronger overlap via shared tokens
    ta, tb = set(a.lower().split()), set(b.lower().split())
    if not ta or not tb:
        return False
    return len(ta & tb) / max(len(ta), len(tb)) >= 0.5


def _time_to_frame(t: float, fps: float) -> int:
    return max(0, int(round(float(t) * fps)))


def _frame_to_time(frame_idx: int, fps: float) -> float:
    return float(frame_idx) / fps if fps > 0 else 0.0


def collect_refine_frames(
    items: list[SubtitleItem],
    fps: float,
    total_frames: int,
    window_frames: int,
) -> set[int]:
    """Frame indices needed to refine all cue start/end edges."""
    needed: set[int] = set()
    total = max(1, int(total_frames))
    win = max(1, int(window_frames))
    for item in items:
        s = _time_to_frame(item["start"], fps)
        e = _time_to_frame(item["end"], fps)
        for f in range(max(0, s - win), min(total, s + win + 1)):
            needed.add(f)
        for f in range(max(0, e - win), min(total, e + win + 1)):
            needed.add(f)
    return needed


def refine_edge_from_presence(
    presence: dict[int, bool],
    coarse_frame: int,
    window_frames: int,
    total_frames: int,
    find_start: bool,
) -> int:
    """
    Find first (start) or last (end) frame with presence=True in the local window.
    Falls back to ``coarse_frame`` if nothing matches.
    """
    win = max(1, int(window_frames))
    lo = max(0, coarse_frame - win)
    hi = min(int(total_frames) - 1, coarse_frame + win)
    if find_start:
        for f in range(lo, hi + 1):
            if presence.get(f):
                return f
        return coarse_frame
    last = coarse_frame
    found = False
    for f in range(lo, hi + 1):
        if presence.get(f):
            last = f
            found = True
    return last if found else coarse_frame


def snap_abutting(items: list[SubtitleItem], abut_gap_max: float = 0.08) -> None:
    """Resolve overlaps and tiny gaps between neighbouring cues (in-place)."""
    if len(items) < 2:
        return
    for i in range(1, len(items)):
        prev, curr = items[i - 1], items[i]
        gap = float(curr["start"]) - float(prev["end"])
        if gap < 0:
            boundary = (float(prev["end"]) + float(curr["start"])) / 2.0
            prev["end"] = boundary
            curr["start"] = boundary
        elif gap <= abut_gap_max:
            prev["end"] = curr["start"]
        if float(prev["end"]) <= float(prev["start"]):
            prev["end"] = float(prev["start"]) + 1.0 / 30.0
        if float(curr["end"]) <= float(curr["start"]):
            curr["end"] = float(curr["start"]) + 1.0 / 30.0


def snap_abutting_by_track(items: list[SubtitleItem], abut_gap_max: float = 0.08) -> None:
    """snap_abutting within each track; cues of different tracks may overlap freely."""
    by_track: dict[int, list[SubtitleItem]] = {}
    for item in items:
        by_track.setdefault(int(item.get("track", 0)), []).append(item)
    for group in by_track.values():
        group.sort(key=lambda it: float(it["start"]))
        snap_abutting(group, abut_gap_max=abut_gap_max)


def _track_of(item: SubtitleItem) -> int:
    return int(item.get("track", 0))


def refine_subtitle_boundaries(
    items: list[SubtitleItem],
    video_path: str,
    image_pipeline: Any | list[Any],
    ocr_engine: Any,
    min_conf: float,
    fps: float,
    total_frames: int,
    window_frames: int,
    abut_gap_max: float = 0.08,
    cancellation: Any | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    known_texts: dict[tuple[int, int], str] | None = None,
) -> list[SubtitleItem]:
    """
    Re-OCR every frame in a ±window around each coarse start/end and snap
    boundaries to the first/last frame where the cue text is present.

    ``image_pipeline`` is one pipeline, or a list indexed by each item's
    ``track``; all tracks are refined in a single pass over the video.

    ``known_texts`` holds the text already recognised per (track, frame). Those
    frames are not OCRed again, and with nothing left to read the video pass is skipped.
    """
    pipelines = image_pipeline if isinstance(image_pipeline, list) else [image_pipeline]
    if not items or fps <= 0:
        return items

    needed = collect_refine_frames(items, fps, total_frames, window_frames)
    if not needed:
        return items

    # Each frame belongs only to a few nearby edges. Indexing those edges
    # avoids comparing every OCR result with every cue in the whole video.
    cues_by_frame: dict[int, list[int]] = {}
    for i, item in enumerate(items):
        s = _time_to_frame(item["start"], fps)
        e = _time_to_frame(item["end"], fps)
        for boundary in (s, e):
            lo = max(0, boundary - window_frames)
            hi = min(max(0, total_frames - 1), boundary + window_frames)
            for frame_idx in range(lo, hi + 1):
                cues_by_frame.setdefault(frame_idx, []).append(i)

    presence_by_cue: list[dict[int, bool]] = [{} for _ in items]
    known = known_texts or {}

    def note_text(frame_idx: int, track: int, text: str) -> None:
        for i in cues_by_frame[frame_idx]:
            if _track_of(items[i]) == track:
                presence_by_cue[i][frame_idx] = text_matches_cue(text, str(items[i].get("text", "")))

    # OCR only the tracks that have an edge near a frame, and only where the text is not known yet.
    to_read: dict[int, list[int]] = {}
    for frame_idx in needed:
        for track in sorted({_track_of(items[i]) for i in cues_by_frame.get(frame_idx, [])}):
            if (track, frame_idx) in known:
                note_text(frame_idx, track, known[(track, frame_idx)])
            else:
                to_read.setdefault(frame_idx, []).append(track)

    batch: list[tuple[int, int, Any]] = []

    def read_batch() -> None:
        results = ocr_engine.predict_batch([image for _, _, image in batch])
        for (frame_idx, track, _), raw in zip(batch, results, strict=True):
            text, _conf = PaddleWrapper.parse_results(raw, min_conf)
            note_text(frame_idx, track, text)
        batch.clear()

    reporter_log_every = max(1, len(to_read) // 10)
    scanned = 0

    if to_read:
        last_frame = max(to_read)
        video = VideoProvider(video_path, step=1)
        try:
            for frame_idx, _timestamp, frame in video:
                if cancellation is not None and getattr(cancellation, "is_cancelled_sync", lambda: False)():
                    logger.info("Edge refine cancelled.")
                    return items
                if frame_idx > last_frame:
                    break
                if frame_idx not in to_read:
                    continue

                for track in to_read[frame_idx]:
                    pipeline = pipelines[track] if track < len(pipelines) else pipelines[0]
                    roi = pipeline.crop_roi(frame)
                    if roi is None:
                        note_text(frame_idx, track, "")
                    else:
                        # A copy: the crop would keep its whole frame in memory.
                        batch.append((frame_idx, track, roi.copy()))
                if len(batch) >= OCR_BATCH:
                    read_batch()

                scanned += 1
                if on_progress and scanned % reporter_log_every == 0:
                    on_progress(scanned, len(to_read))
            if batch:
                read_batch()
        finally:
            video.release()

    for i, item in enumerate(items):
        s0 = _time_to_frame(item["start"], fps)
        e0 = _time_to_frame(item["end"], fps)
        s1 = refine_edge_from_presence(presence_by_cue[i], s0, window_frames, total_frames, find_start=True)
        e1 = refine_edge_from_presence(presence_by_cue[i], e0, window_frames, total_frames, find_start=False)
        if e1 < s1:
            e1 = s1
        item["start"] = _frame_to_time(s1, fps)
        # Inclusive last frame → end just after that frame
        item["end"] = _frame_to_time(e1 + 1, fps)

    snap_abutting_by_track(items, abut_gap_max=abut_gap_max)
    logger.info("Edge refine done: read %d of %d frames for %d cues.", scanned, len(needed), len(items))
    return items
