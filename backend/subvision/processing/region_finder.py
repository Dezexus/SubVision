"""Finds where a video shows its subtitles.

Text is read on frames spread over the whole video. Subtitles are the lines that keep
one place and one alignment while their text changes. A watermark keeps its text, a
sign in the scene keeps no place.
"""

import logging
from dataclasses import dataclass, field
from statistics import median
from typing import Any

import cv2

from subvision.core.cancellation import CancellationToken
from subvision.core.exceptions import TaskCancelledError
from subvision.core.video_io import extract_frame_cv2, get_video_metadata
from subvision.processing.aggregator import Box, union_box
from subvision.processing.interfaces import OCRReporter
from subvision.processing.ocr_engine import OCR_BATCH, get_paddle_engine, text_lines
from subvision.processing.text_utils import is_similar, normalize_text

logger = logging.getLogger(__name__)

_MIN_SAMPLES, _MAX_SAMPLES = 24, 96
_SAMPLE_EVERY_SEC = 1.5
# Text stays readable at this width, and large frames are read several times faster.
_READ_WIDTH = 1280
_MIN_CONF = 0.8

# The same text in the same place for longer than any cue, on most samples in between.
_STATIC_SEC = 15.0
_STATIC_SHARE = 0.6
# Lines of one alignment have their center or an edge this close, in frame widths.
_ALIGNED = 0.02
_MIN_ALIGNED_SHARE = 0.6
# Fewer different texts than this may be titles or signs that happen to share a place.
_MIN_TEXTS = 3
_MIN_TEXTS_SHORT = 2
_SHORT_VIDEO_SEC = 30.0
# Free side margin of a region, in frame widths: the longest line may not be among the samples.
_SIDE_MARGIN = 0.03


@dataclass(frozen=True)
class Line:
    """A line of text read on a sampled frame, in frame pixels."""

    sample: int
    time: float
    text: str
    box: Box

    @property
    def middle(self) -> float:
        return self.box[1] + self.box[3] / 2


@dataclass
class _Band:
    """Lines at one height of the frame."""

    lines: list[Line] = field(default_factory=list)
    # Which point of the lines stays put: 0 left edge, 0.5 center, 1 right edge.
    align: float = 0.5
    anchor: float = 0.0

    @property
    def middle(self) -> float:
        return median(line.middle for line in self.lines)

    @property
    def line_height(self) -> float:
        return median(line.box[3] for line in self.lines)

    @property
    def texts(self) -> int:
        return len({line.text.lower() for line in self.lines})


def _point(line: Line, align: float) -> float:
    return line.box[0] + line.box[2] * align


def _overlap(a: Box, b: Box) -> float:
    """Intersection over union."""
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / (a[2] * a[3] + b[2] * b[3] - w * h)


def split_static(lines: list[Line]) -> tuple[list[Line], list[Line]]:
    """Separate watermarks and other text that stays on screen: (changing, static)."""
    groups: list[list[Line]] = []
    for line in lines:
        for group in groups:
            if _overlap(group[-1].box, line.box) > 0.6 and is_similar(group[-1].text, line.text, 0.7):
                group.append(line)
                break
        else:
            groups.append([line])
    changing, static = [], []
    for group in groups:
        lasts = group[-1].time - group[0].time > _STATIC_SEC
        steady = len(group) >= _STATIC_SHARE * (group[-1].sample - group[0].sample + 1)
        (static if lasts and steady else changing).extend(group)
    return changing, static


def _bands(lines: list[Line], frame_width: int) -> list[_Band]:
    """Group lines by height and keep the aligned ones of each group."""
    bands: list[_Band] = []
    for line in sorted(lines, key=lambda item: item.middle):
        band = bands[-1] if bands else None
        same_size = band and 0.6 < line.box[3] / band.line_height < 1.7
        if band and same_size and abs(line.middle - band.middle) < 0.5 * band.line_height:
            band.lines.append(line)
        else:
            bands.append(_Band([line]))
    for band in bands:
        best: list[Line] = []
        # The center first: with equal support it is the usual alignment.
        for align in (0.5, 0.0, 1.0):
            for candidate in band.lines:
                anchor = _point(candidate, align)
                aligned = [line for line in band.lines if abs(_point(line, align) - anchor) <= _ALIGNED * frame_width]
                if len(aligned) > len(best):
                    best, band.align, band.anchor = aligned, align, anchor
        if len(best) < _MIN_ALIGNED_SHARE * len(band.lines):
            best = []
        band.lines = best
    return [band for band in bands if band.lines]


def _belongs(band: _Band, main: _Band, frame_width: int) -> bool:
    """Whether a band is another line of the same subtitles: shown together with it, right next to it."""
    distance = abs(band.middle - main.middle)
    if distance > 2.2 * main.line_height or not 0.6 < band.line_height / main.line_height < 1.7:
        return False
    if abs(median(_point(line, main.align) for line in band.lines) - main.anchor) > 2 * _ALIGNED * frame_width:
        return False
    return bool({line.sample for line in band.lines} & {line.sample for line in main.lines})


def find_region(lines: list[Line], width: int, height: int, min_texts: int = _MIN_TEXTS) -> tuple[Box, Line] | None:
    """Region of the subtitles and their longest line seen, or None if nothing looks like subtitles."""
    changing, static = split_static([line for line in lines if any(c.isalpha() for c in line.text)])
    bands = _bands(changing, width)
    candidates = [band for band in bands if band.texts >= min_texts]
    if not candidates:
        return None
    # The most different texts; of equals the lower one.
    main = max(candidates, key=lambda band: (band.texts, band.middle))
    # From the nearest: a third line touches the second, not the first.
    lines_of_text = [main]
    for band in sorted((b for b in bands if b is not main), key=lambda b: abs(b.middle - main.middle)):
        if any(_belongs(band, known, width) for known in lines_of_text):
            lines_of_text.append(band)

    seen = [line for band in lines_of_text for line in band.lines]
    text_box = union_box(line.box for line in seen)
    if text_box is None:
        return None
    x, y, w, h = text_box
    pad = round(0.4 * main.line_height)
    top, bottom = _rows(y, y + h, static, height, pad, main.line_height)
    left, right = _sides(main, x, x + w, static, (top, bottom), width, pad)
    return (left, top, right - left, bottom - top), max(seen, key=lambda line: line.box[2])


def _rows(y0: int, y1: int, static: list[Line], height: int, pad: int, line_height: float) -> tuple[int, int]:
    """Pad a region above and below, but not into a watermark there: it would be read as part of every subtitle."""
    top, bottom = max(0, y0 - pad), min(height, y1 + pad)
    # Boxes of neighbouring lines may overlap a little.
    slack = 0.25 * line_height
    for line in static:
        _, y, _, h = line.box
        if y >= y1 - slack:
            bottom = min(bottom, y)
        elif y + h <= y0 + slack:
            top = max(top, y + h)
    return top, bottom


def _sides(main: _Band, x0: int, x1: int, static: list[Line], rows: tuple[int, int], width: int, pad: int) -> tuple[int, int]:
    """Widen a region for lines longer than the sampled ones, up to a watermark on the same rows."""
    margin = round(_SIDE_MARGIN * width)
    left, right = margin, width - margin
    for line in static:
        x, y, w, h = line.box
        if y + h <= rows[0] or y >= rows[1]:
            continue
        if x >= x1:
            right = min(right, x - pad)
        elif x + w <= x0:
            left = max(left, x + w + pad)
    if main.align == 0.5:
        reach = min(main.anchor - left, right - main.anchor)
        left, right = round(main.anchor - reach), round(main.anchor + reach)
    elif main.align == 0.0:
        left = x0 - pad
    else:
        right = x1 + pad
    return max(0, min(left, x0 - pad)), min(width, max(right, x1 + pad))


def _sample_frames(total_frames: int, fps: float) -> list[int]:
    wanted = round(total_frames / max(fps, 1.0) / _SAMPLE_EVERY_SEC)
    count = min(max(total_frames, 1), max(_MIN_SAMPLES, min(_MAX_SAMPLES, wanted)))
    return [int((i + 0.5) * total_frames / count) for i in range(count)]


def run_region_finder(video_path: str, params: dict[str, Any], reporter: OCRReporter, cancellation: CancellationToken) -> dict[str, Any]:
    """Look for subtitles outside ``exclude`` (regions of other tracks).

    Returns the region, None if there is none, and the frame that shows its longest line.
    """
    meta = get_video_metadata(video_path)
    width, height, fps = meta["width"], meta["height"], meta["fps"]
    exclude = [box for box in params.get("exclude") or [] if len(box) == 4 and box[2] > 0 and box[3] > 0]
    engine = get_paddle_engine(lang=str(params.get("languages", "en")), use_gpu=True)
    frames = _sample_frames(meta["total_frames"], fps)
    scale = min(1.0, _READ_WIDTH / width)

    lines: list[Line] = []
    for start in range(0, len(frames), OCR_BATCH):
        if cancellation.is_cancelled_sync():
            raise TaskCancelledError("Job cancelled by user.")
        reporter.progress(start, len(frames), "...")
        batch: list[tuple[int, Any]] = []
        for sample in range(start, min(start + OCR_BATCH, len(frames))):
            # The shape of the stored frame turns off aspect correction: regions are in stored pixels.
            found = extract_frame_cv2(video_path, frames[sample], dar=width / height)
            if found is not None:
                batch.append((sample, cv2.resize(found[0], None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else found[0]))
        for (sample, _), result in zip(batch, engine.predict_batch([image for _, image in batch]), strict=True):
            for text, box in text_lines(result, _MIN_CONF):
                x, y, w, h = (round(v / scale) for v in box)
                if w <= 0 or h <= 0 or any(ex <= x + w / 2 <= ex + ew and ey <= y + h / 2 <= ey + eh for ex, ey, ew, eh in exclude):
                    continue
                lines.append(Line(sample, frames[sample] / fps, normalize_text(text), (x, y, w, h)))
    reporter.progress(len(frames), len(frames), "00:00")

    short = meta["total_frames"] / fps < _SHORT_VIDEO_SEC
    found_region = find_region(lines, width, height, _MIN_TEXTS_SHORT if short else _MIN_TEXTS)
    if found_region is None:
        logger.info("No subtitles found in %d samples, %d lines of text", len(frames), len(lines))
        return {"region": None, "frame": None}
    region, longest = found_region
    logger.info("Subtitle region %s from %d samples, longest line %r", region, len(frames), longest.text)
    return {"region": list(region), "frame": frames[longest.sample]}
