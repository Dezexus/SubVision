from typing import Any

SubtitleItem = dict[str, Any]

# Seconds. Wide enough for the rest of one OCR sample, too narrow to swallow a real pause.
ABUT_GAP_MAX = 0.08


def snap_abutting(items: list[SubtitleItem], abut_gap_max: float = ABUT_GAP_MAX, min_duration: float = 1.0 / 30.0) -> None:
    """Resolve overlaps and tiny gaps between neighbouring cues (in-place)."""
    for i in range(1, len(items)):
        prev, curr = items[i - 1], items[i]
        gap = float(curr["start"]) - float(prev["end"])
        if gap < 0:
            # Split at the middle of the overlap.
            boundary = (float(prev["end"]) + float(curr["start"])) / 2.0
            prev["end"] = boundary
            curr["start"] = boundary
        elif gap <= abut_gap_max:
            # Continuous dialogue: the cues meet.
            prev["end"] = curr["start"]
        if float(prev["end"]) <= float(prev["start"]):
            prev["end"] = float(prev["start"]) + min_duration
        if float(curr["end"]) <= float(curr["start"]):
            curr["end"] = float(curr["start"]) + min_duration


def snap_abutting_by_track(items: list[SubtitleItem], abut_gap_max: float = ABUT_GAP_MAX) -> None:
    """snap_abutting within each track; cues of different tracks may overlap freely."""
    by_track: dict[int, list[SubtitleItem]] = {}
    for item in items:
        by_track.setdefault(int(item.get("track", 0)), []).append(item)
    for group in by_track.values():
        group.sort(key=lambda it: float(it["start"]))
        snap_abutting(group, abut_gap_max=abut_gap_max)
