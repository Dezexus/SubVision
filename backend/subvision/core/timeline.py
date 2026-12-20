"""Real presentation times of video frames.

OCR sampling, boundary refinement and effect maps all work on frame numbers and
on "nominal" time, ``frame / average_fps``. On a variable frame rate video that
drifts from what the viewer sees, by seconds in a screen recording. ``Timeline``
converts between the two where times enter (subtitles for a render) and leave
(recognised cues, timestamps of written frames).

Times count from the first video frame.
"""

import bisect
import functools
import logging
import os
from dataclasses import dataclass, field
from typing import Any

import av

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Timeline:
    fps: float
    # Frame times in seconds; empty for a constant frame rate, where nominal time is exact.
    times: tuple[float, ...] = field(default=(), repr=False)
    # How much later than the container (usually its audio) the video starts.
    start_offset: float = 0.0
    frame_count: int = 0

    @property
    def is_vfr(self) -> bool:
        return bool(self.times)

    def frame_to_time(self, frame: float) -> float:
        """Time of a frame number. Fractions interpolate; past the end continues at the average rate."""
        if not self.times:
            return frame / self.fps
        last = len(self.times) - 1
        if frame <= 0:
            return self.times[0]
        if frame >= last:
            return self.times[last] + (frame - last) / self.fps
        i = int(frame)
        return self.times[i] + (self.times[i + 1] - self.times[i]) * (frame - i)

    def time_to_frame(self, seconds: float) -> float:
        """Inverse of frame_to_time."""
        if not self.times:
            return seconds * self.fps
        last = len(self.times) - 1
        if seconds <= self.times[0]:
            return 0.0
        if seconds >= self.times[last]:
            return last + (seconds - self.times[last]) * self.fps
        i = bisect.bisect_right(self.times, seconds) - 1
        return i + (seconds - self.times[i]) / (self.times[i + 1] - self.times[i])

    def to_real(self, cue: dict[str, Any]) -> dict[str, Any]:
        """Cue with nominal start/end moved to real time."""
        if not self.times:
            return cue
        return {**cue, "start": self.frame_to_time(cue["start"] * self.fps), "end": self.frame_to_time(cue["end"] * self.fps)}

    def to_nominal(self, cue: dict[str, Any]) -> dict[str, Any]:
        """Cue with real start/end moved to nominal time."""
        if not self.times:
            return cue
        return {**cue, "start": self.time_to_frame(cue["start"]) / self.fps, "end": self.time_to_frame(cue["end"]) / self.fps}


@functools.lru_cache(maxsize=8)
def _read_timeline(video_path: str, mtime: float) -> Timeline:
    with av.open(video_path) as container:
        stream = container.streams.video[0]
        fps = float(stream.average_rate) if stream.average_rate else 25.0
        base = float(stream.time_base)
        pts: list[int | None] = []
        for packet in container.demux(stream):
            if packet.size == 0 or getattr(packet, "is_discard", False):
                continue
            pts.append(packet.pts)
        count = len(pts)
        if not pts or None in pts:
            # Formats without presentation times (AVI) have a constant rate.
            return Timeline(fps, frame_count=count)
        pts.sort()
        container_start = (container.start_time or 0) / av.time_base
        offset = max(0.0, pts[0] * base - container_start)

    times = tuple((p - pts[0]) * base for p in pts)
    increasing = all(b > a for a, b in zip(times, times[1:], strict=False))
    drift = max(abs(t - i / fps) for i, t in enumerate(times))
    # Up to half a frame is container timestamp rounding, not a variable rate.
    if not increasing or drift <= 0.5 / fps:
        return Timeline(fps, start_offset=offset, frame_count=count)
    logger.info("Variable frame rate: %d frames, average %.2f fps, drift up to %.2f s", len(times), fps, drift)
    return Timeline(fps, times, offset, count)


def get_timeline(video_path: str) -> Timeline:
    """Timeline of a video. Reads packet headers only, without decoding."""
    return _read_timeline(video_path, os.path.getmtime(video_path))
