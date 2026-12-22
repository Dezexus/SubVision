import logging
import time
from dataclasses import dataclass
from typing import Any

from subvision.processing.ocr_engine import OCR_BATCH, PaddleWrapper, get_paddle_engine, text_lines
from subvision.processing.aggregator import Box, SubtitleAggregator, SubtitleItem, union_box
from subvision.processing.edge_refine import refine_subtitle_boundaries
from subvision.processing.filters import ImagePipeline
from subvision.processing.video_reader import VideoProvider
from subvision.processing.interfaces import OCRReporter, CancellationToken
from subvision.processing.presets import resolve_config

logger = logging.getLogger(__name__)

MAX_REGIONS = 3


def resolve_rois(params: dict[str, Any]) -> list[list[int]]:
    """One ROI per subtitle track. `rois` wins over the legacy single `roi`."""
    rois = [list(r) for r in (params.get("rois") or []) if r and len(r) == 4]
    if not rois:
        rois = [list(params.get("roi") or [0, 0, 0, 0])]
    return rois[:MAX_REGIONS]


@dataclass
class _Track:
    index: int
    pipeline: ImagePipeline
    aggregator: SubtitleAggregator
    last_text: str = ""
    last_conf: float = 0.0
    # Where the last text is on the frame.
    last_box: Box | None = None
    # The last inference failed, so what is on screen is unknown.
    unread: bool = False
    # An empty ROI means "whole frame" only for the first region; extra empty
    # regions are placeholders and must not OCR the whole frame.
    enabled: bool = True


@dataclass
class _Sample:
    """One sampled frame of a track, waiting for its turn to reach the aggregator."""

    track: _Track
    frame_idx: int
    timestamp: float
    # Region to recognise; None when it is outside the frame.
    image: Any = None
    # Unchanged since the previous sample: repeat its text. ``image`` is read only if that failed.
    repeat: bool = False


class _SampleQueue:
    """Recognises samples in batches and feeds them to the aggregators in frame order."""

    def __init__(self, engine: Any, min_conf: float) -> None:
        self._engine = engine
        self._min_conf = min_conf
        self._samples: list[_Sample] = []
        self._images = 0
        # Text per (track, frame) that was really recognised, for boundary refinement to reuse.
        self.known_texts: dict[tuple[int, int], str] = {}

    def add(self, sample: _Sample) -> None:
        self._samples.append(sample)
        self._images += sample.image is not None and not sample.repeat
        if self._images >= OCR_BATCH:
            self.flush()

    def flush(self) -> None:
        samples, self._samples, self._images = self._samples, [], 0
        images = [s.image for s in samples if s.image is not None and not s.repeat]
        results = iter(self._engine.predict_batch(images) if images else [])
        for sample in samples:
            track = sample.track
            if sample.image is None:
                track.last_text, track.last_conf, track.last_box, track.unread = "", 0.0, None, False
            elif not sample.repeat:
                self._read(sample, next(results))
            elif track.unread:
                # "No text" would be a guess: read this frame instead of repeating it.
                self._read(sample, self._engine.predict_batch([sample.image])[0])
            track.aggregator.add_result(track.last_text, track.last_conf, sample.timestamp, track.last_box)

    def _read(self, sample: _Sample, raw: Any) -> None:
        track = sample.track
        track.last_text, track.last_conf = PaddleWrapper.parse_results(raw, self._min_conf)
        box = union_box(box for _, box in text_lines(raw, self._min_conf))
        left, top = track.pipeline.roi_origin
        track.last_box = (box[0] + left, box[1] + top, box[2], box[3]) if box else None
        track.unread = raw is None
        if raw is not None:
            self.known_texts[(track.index, sample.frame_idx)] = track.last_text


def merge_tracks(per_track: list[list[SubtitleItem]]) -> list[SubtitleItem]:
    """Tag items with their track, order by start, and number them globally."""
    merged = [{**item, "track": t} for t, items in enumerate(per_track) for item in items]
    merged.sort(key=lambda it: (it["start"], it["track"]))
    for i, item in enumerate(merged, start=1):
        item["id"] = i
    return merged


def run_ocr_pipeline(video_path: str, params: dict[str, Any], reporter: OCRReporter, cancellation: CancellationToken) -> list[dict[str, Any]] | None:
    logger.info("Starting OCR pipeline")

    config = resolve_config(params)
    conf_threshold_pct = float(config.get("min_conf", 80.0))
    min_conf = conf_threshold_pct / 100.0
    step = int(config.get("step", 5))
    rois = resolve_rois(params)

    try:
        video = VideoProvider(video_path, step=step)
    except Exception as e:
        logger.error("Failed to initialize VideoProvider: %s", e)
        raise

    logger.info(
        "Video parsed: %dx%d, %.2f fps, %d frames, OCR step=%d, regions=%d",
        video.width,
        video.height,
        video.fps,
        video.total_frames,
        step,
        len(rois),
    )
    reporter.set_total(video.total_frames)

    ocr_engine = get_paddle_engine(lang=str(params.get("languages", "en")), use_gpu=True)

    # Live subtitle_new events need IDs unique across tracks; the final list is
    # renumbered by merge_tracks.
    live_ids = iter(range(1, 1 << 62))

    def _make_track(index: int, roi: list[int]) -> _Track:
        aggregator = SubtitleAggregator(
            min_conf=min_conf,
            gap_tolerance=int(config.get("gap_tolerance", 5)),
            fps=video.fps,
            min_event_frames_mult=float(config.get("min_event_frames_mult", 2.0)),
            step=step,
        )
        aggregator.on_new_subtitle = lambda item: reporter.subtitle({**video.timeline.to_real(item), "id": next(live_ids), "track": index})
        enabled = index == 0 or (roi[2] > 0 and roi[3] > 0)
        return _Track(index, ImagePipeline(roi=roi, config=config), aggregator, enabled=enabled)

    tracks = [_make_track(i, roi) for i, roi in enumerate(rois)]

    queue = _SampleQueue(ocr_engine, min_conf)

    start_time = time.time()
    total_frames = video.total_frames

    try:
        for frame_idx, timestamp, frame in video:
            if cancellation.is_cancelled_sync():
                logger.info("OCR process cancelled by user request.")
                return None

            if frame_idx > 0 and frame_idx % 25 == 0:
                elapsed = time.time() - start_time
                eta_sec = int((total_frames - frame_idx) * (elapsed / frame_idx))
                reporter.progress(frame_idx, total_frames, f"{eta_sec // 60:02d}:{eta_sec % 60:02d}")

            for track in tracks:
                if not track.enabled:
                    continue
                roi_crop = track.pipeline.crop_roi(frame)
                if roi_crop is None:
                    queue.add(_Sample(track, frame_idx, timestamp))
                else:
                    # Periodic forced reads are still controlled by ImagePipeline.max_continuous_skips.
                    unchanged = track.pipeline.check_motion(roi_crop)
                    # A copy: the crop would keep its whole frame in memory.
                    queue.add(_Sample(track, frame_idx, timestamp, roi_crop.copy(), repeat=unchanged))
        queue.flush()

        items = merge_tracks([track.aggregator.finalize() for track in tracks])

        # Frame-accurate edges: OCR every frame in ±step around each coarse boundary.
        window = max(step, 3)
        reporter.log(f"Refining boundaries (±{window} frames) for {len(items)} cues...")
        logger.info("Edge refine window=%d frames, cues=%d", window, len(items))

        def _on_refine_progress(done: int, total: int) -> None:
            # Keep bar under 100% until the worker sends finish.
            almost = max(total_frames - 1, 1)
            reporter.progress(almost, total_frames, f"refine {done}/{total}")

        items = refine_subtitle_boundaries(
            items=items,
            video_path=video_path,
            image_pipeline=[track.pipeline for track in tracks],
            ocr_engine=ocr_engine,
            min_conf=min_conf,
            fps=video.fps,
            total_frames=total_frames,
            window_frames=window,
            abut_gap_max=tracks[0].aggregator.abut_gap_max,
            cancellation=cancellation,
            on_progress=_on_refine_progress,
            known_texts=queue.known_texts,
        )
        items = [video.timeline.to_real(item) for item in items]

        if cancellation.is_cancelled_sync():
            return None

        reporter.subtitles_replace(items)
        skipped = sum(track.pipeline.skipped_count for track in tracks)
        skip_msg = f"Smart Skip: {skipped} frames"
        reporter.log(skip_msg)
        logger.info(skip_msg)
        logger.info("OCR pipeline completed successfully (%d cues).", len(items))
        return items
    finally:
        video.release()
