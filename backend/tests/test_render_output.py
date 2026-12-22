"""Real ffmpeg round trips: frame times, audio tracks and containers survive a render."""

import shutil
import subprocess
import tempfile

import av
import numpy as np
import pytest

from subvision.core.timeline import Timeline, get_timeline
from subvision.core.video_io import extract_frame_cv2, get_video_metadata
from subvision.rendering.models import RenderTaskConfig
from subvision.rendering.pipeline import render_blur_pipeline

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")

# 60 fps for 2 s, 10 fps for 2 s, 30 fps for 2 s.
VFR = ["-vf", "select='lt(t,2)+gte(t,2)*lt(t,4)*not(mod(n,6))+gte(t,4)*not(mod(n,2))'", "-fps_mode", "vfr"]


def _make(path, *extra, rate=60, inputs=(), codec=("-c:v", "libx264", "-preset", "ultrafast")):
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=320x180:r={rate}:d=6"]
    subprocess.run([*cmd, *inputs, *codec, "-pix_fmt", "yuv420p", *extra, str(path)], check=True)
    return str(path)


def _frame_times(path):
    with av.open(path) as container:
        stream = container.streams.video[0]
        return [float(f.pts * stream.time_base) - container.start_time / av.time_base for f in container.decode(stream)]


def _audio_packets(path):
    with av.open(path) as container:
        streams = container.streams.audio
        return [[bytes(p) for p in container.demux(s) if p.size] for s in streams] if len(streams) < 2 else [_one_track(path, i) for i in range(len(streams))]


def _one_track(path, index):
    with av.open(path) as container:
        return [bytes(p) for p in container.demux(container.streams.audio[index]) if p.size]


async def _render(source, tmp_path, **settings):
    class Storage:
        def source_path(self, _key):
            return source

        def work_dir(self):
            return tempfile.TemporaryDirectory(dir=tmp_path)

        def publish(self, src, key):
            shutil.move(src, tmp_path / key)

    class Reporter:
        def __getattr__(self, _name):
            return lambda *args, **kwargs: None

    class Cancellation:
        def is_cancelled_sync(self):
            return False

    cue = {"start": 2.5, "end": 3.5, "text": "Hello there"}
    blur = {"mode": "blur", "y": 120, "font_size": 30, "sigma": 15, "encoder": "libx264", **settings}
    config = RenderTaskConfig(filename=source.rsplit("/", 1)[-1], client_id="c", blur_settings=blur, subtitles=[cue])
    return str(tmp_path / await render_blur_pipeline(config, Storage(), Reporter(), Cancellation()))


def test_constant_rate_stays_nominal(tmp_path):
    timeline = get_timeline(_make(tmp_path / "cfr.mp4", rate=30))
    assert not timeline.is_vfr
    cue = {"start": 1.0, "end": 2.0}
    assert timeline.to_real(cue) is cue and timeline.to_nominal(cue) is cue


def test_millisecond_timestamps_are_not_variable_rate(tmp_path):
    # Matroska rounds times to 1 ms.
    assert not get_timeline(_make(tmp_path / "cfr.mkv", rate="30000/1001")).is_vfr


def test_timeline_round_trip():
    timeline = Timeline(10.0, (0.0, 0.1, 0.5, 0.6))
    for frame in (0, 0.5, 1, 2.25, 3, 7):
        assert timeline.time_to_frame(timeline.frame_to_time(frame)) == pytest.approx(frame)
    assert timeline.frame_to_time(1.5) == pytest.approx(0.3)


def test_variable_rate_times_and_frame_lookup(tmp_path):
    path = _make(tmp_path / "vfr.mp4", *VFR)
    timeline = get_timeline(path)
    assert timeline.is_vfr
    real = _frame_times(path)
    assert timeline.times == pytest.approx(real, abs=1e-4)
    # The nominal grid used to be off by far more than a frame.
    assert max(abs(t - i / timeline.fps) for i, t in enumerate(real)) > 0.5

    with av.open(path) as container:
        frames = [f.to_ndarray(format="bgr24") for f in container.decode(video=0)]
    for i in (0, 60, 125, 130, 150, len(frames) - 1):
        found, _ = extract_frame_cv2(path, real[i] * timeline.fps)
        assert np.array_equal(found, frames[i]), i


def test_frame_lookup_counts_from_the_first_video_frame(tmp_path):
    plain = _make(tmp_path / "plain.mp4", rate=30)
    late = str(tmp_path / "late.mp4")
    audio = ["-f", "lavfi", "-i", "sine=440:d=6"]
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *audio, "-itsoffset", "0.1", "-i", plain, "-map", "1:v", "-map", "0:a", "-c:v", "copy", late], check=True)
    assert get_timeline(late).start_offset == pytest.approx(0.1, abs=0.002)
    for i in (0, 1, 50, 179):
        assert np.array_equal(extract_frame_cv2(late, i)[0], extract_frame_cv2(plain, i)[0]), i


@pytest.mark.asyncio
async def test_variable_rate_render_keeps_times_and_hides_the_right_frames(tmp_path):
    source = _make(tmp_path / "vfr.mp4", *VFR)
    out = await _render(source, tmp_path)
    times = _frame_times(source)
    assert _frame_times(out) == pytest.approx(times, abs=0.001)

    def zone(path):
        with av.open(path) as container:
            return [f.to_ndarray(format="gray")[75:115, 100:220].astype(int) for f in container.decode(video=0)]

    changed = [t for t, a, b in zip(times, zone(source), zone(out), strict=True) if np.abs(a - b).mean() > 8]
    assert 2.3 <= min(changed) <= 2.5 and 3.4 <= max(changed) <= 3.7


@pytest.mark.asyncio
async def test_render_copies_every_audio_track_and_metadata(tmp_path):
    inputs = ["-f", "lavfi", "-i", "sine=440:d=6", "-f", "lavfi", "-i", "sine=880:d=6"]
    source = _make(tmp_path / "two.mp4", "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:a", "aac", "-metadata", "title=Keep me", rate=30, inputs=inputs)
    out = await _render(source, tmp_path, quality="max")
    assert len(_audio_packets(source)) == 2
    assert _audio_packets(out) == _audio_packets(source)
    with av.open(out) as container:
        assert container.metadata["title"] == "Keep me"


@pytest.mark.asyncio
async def test_render_keeps_a_late_video_start(tmp_path):
    audio = ["-itsoffset", "-0.2", "-f", "lavfi", "-i", "sine=440:d=6"]
    source = _make(tmp_path / "late.mkv", "-c:a", "aac", rate=30, inputs=audio)
    offset = get_timeline(source).start_offset
    assert offset > 0.1
    assert get_timeline(await _render(source, tmp_path)).start_offset == pytest.approx(offset, abs=0.03)


@pytest.mark.asyncio
async def test_webm_source_renders_to_mkv(tmp_path):
    audio = ["-f", "lavfi", "-i", "sine=440:d=6"]
    source = _make(tmp_path / "clip.webm", "-c:a", "libopus", rate=30, inputs=audio, codec=("-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8"))
    out = await _render(source, tmp_path)
    assert out.endswith("_blurred.mkv")
    with av.open(out) as container:
        assert container.streams.video[0].codec_context.name == "h264"
        assert container.streams.audio[0].codec_context.name in ("opus", "libopus")


def test_matroska_metadata_counts_frames(tmp_path):
    assert get_video_metadata(_make(tmp_path / "v.mkv", rate=30))["total_frames"] == 180


def test_bit_depth_is_reported(tmp_path):
    assert get_video_metadata(_make(tmp_path / "8.mp4"))["bit_depth"] == 8
    ten = _make(tmp_path / "10.mkv", "-pix_fmt", "yuv420p10le", codec=("-c:v", "ffv1"))
    assert get_video_metadata(ten)["bit_depth"] == 10


def test_map_ordered_keeps_order_limits_reads_and_raises():
    import threading
    import time

    from subvision.core.parallel import map_ordered

    read = []

    def source():
        for i in range(50):
            read.append(i)
            yield i

    def slow(i):
        time.sleep(0.002 * (i % 3))
        return i, threading.get_ident()

    results = map_ordered(slow, source(), 4)
    assert next(results)[0] == 0 and len(read) <= 6
    rest = list(results)
    assert [i for i, _ in rest] == list(range(1, 50)) and len({t for _, t in rest}) > 1

    def broken(i):
        if i == 5:
            raise ValueError("boom")
        return i

    with pytest.raises(ValueError, match="boom"):
        list(map_ordered(broken, range(20), 4))
