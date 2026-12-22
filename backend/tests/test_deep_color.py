"""10-bit and HDR sources keep their depth, colors and metadata through a render."""

import shutil
import subprocess

import av
import cv2
import numpy as np
import pytest
from test_render_output import VFR, _frame_times, _render

from subvision.domain.models import BlurSettings
from subvision.rendering.deep_color import _BT601, _BT709, _BT2020, DeepFrame, _hdr_sei, _with_sei, apply_effect, iter_deep_frames
from subvision.rendering.geometry import calculate_text_roi

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")

HDR = "log-level=none:hdr10=1:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,50):max-cll=1000,400"


def _make10(path, *extra, codec=("-c:v", "libx264", "-preset", "ultrafast", "-crf", "8"), rate=30):
    source = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=320x180:r={rate}:d=4"]
    subprocess.run([*source, *codec, "-pix_fmt", "yuv420p10le", *extra, str(path)], check=True, stderr=subprocess.DEVNULL)
    return str(path)


def _side_data(path):
    with av.open(path) as container:
        stream = container.streams.video[0]
        frame = next(container.decode(stream))
        context = stream.codec_context
        data = {d.type.name: bytes(d) for d in frame.side_data.values() if d.type.name in ("MASTERING_DISPLAY_METADATA", "CONTENT_LIGHT_LEVEL")}
        return context.name, frame.format.name, (context.color_primaries, context.color_trc, context.colorspace), data


def _random_frame(full_range=False, matrix=_BT709):
    """Planes of a smooth picture and the 8-bit copy PyAV makes of them."""
    rng = np.random.default_rng(0)

    def plane(h, w, low, high):
        return cv2.resize(rng.integers(low, high, (6, 8)).astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC).clip(low, high).astype(np.uint16)

    # Muted colors: BGR has no room for the rest.
    planes = plane(120, 160, 350, 650), plane(60, 80, 470, 550), plane(60, 80, 470, 550)
    frame = DeepFrame(planes, np.empty(0), full_range, matrix)
    frame.preview = _to_bgr(frame)
    return frame


def _to_bgr(frame):
    return frame.to_av().to_ndarray(format="bgr24", src_colorspace=frame.matrix[0], src_color_range="JPEG" if frame.full_range else "MPEG")


@pytest.mark.parametrize("full_range", [False, True])
@pytest.mark.parametrize("matrix", [_BT709, _BT601, _BT2020])
def test_an_effect_changes_only_its_zone_and_arrives_in_the_right_color(full_range, matrix):
    frame = _random_frame(full_range, matrix)
    original = [p.copy() for p in frame.planes]

    def paint(image):
        image[40:60, 50:110] = (40, 120, 200)
        return image

    result = apply_effect(frame, paint)
    outside = np.ones((120, 160), bool)
    outside[40:60, 50:110] = False
    assert np.array_equal(result.planes[0][outside], original[0][outside])
    for plane in (1, 2):
        assert np.array_equal(result.planes[plane][outside[::2, ::2]], original[plane][outside[::2, ::2]])
    painted = _to_bgr(result)[44:56, 54:106].astype(int)
    assert np.abs(painted - (40, 120, 200)).max() <= 4
    assert np.abs(painted.mean(axis=(0, 1)) - (40, 120, 200)).max() <= 2


def test_removed_text_leaves_no_outline():
    """Glyph edges on a saturated background hold colors that BGR cannot: they must go too."""
    luma, cb, cr = np.full((120, 160), 250, np.uint16), np.full((60, 80), 440, np.uint16), np.full((60, 80), 800, np.uint16)
    clean = DeepFrame((luma.copy(), cb.copy(), cr.copy()), np.empty(0))
    clean.preview = _to_bgr(clean)
    cv2.putText(luma, "Text", (30, 75), cv2.FONT_HERSHEY_SIMPLEX, 1.5, 940, 3)
    glyphs = cv2.resize((luma > 900).astype(np.float32), (80, 60), interpolation=cv2.INTER_AREA)
    cb, cr = ((p * (1 - glyphs) + 512 * glyphs).astype(np.uint16) for p in (cb, cr))
    frame = DeepFrame((luma, cb, cr), np.empty(0))
    frame.preview = _to_bgr(frame)

    def erase(image):
        image[30:90, 20:150] = clean.preview[30:90, 20:150]
        return image

    result = apply_effect(frame, erase)
    text = cv2.dilate((glyphs > 0).astype(np.uint8), None) > 0
    for plane in (1, 2):
        assert np.ptp(result.planes[plane][text].astype(int)) <= 12
    assert np.ptp(result.planes[0][30:90, 20:150].astype(int)) <= 12


def test_an_idle_effect_keeps_the_frame():
    frame = _random_frame()
    assert apply_effect(frame, lambda image: image) is frame


def test_sei_goes_before_the_first_slice_and_is_escaped():
    def unit(kind, body=b"x"):
        data = bytes([kind << 1, 1]) + body
        return len(data).to_bytes(4, "big") + data

    sei = _hdr_sei(None, bytes([0, 0, 0, 0, 1, 0, 0, 0]))
    # maxCLL 0 and maxFALL 1 give 00 00 00 01, which must not look like a start code.
    assert sei == bytes([78, 1, 144, 4, 0, 0, 3, 0, 1, 0x80])
    packet = unit(32) + unit(33) + unit(19) + unit(19)
    tagged = _with_sei(packet, sei)
    assert tagged == unit(32) + unit(33) + len(sei).to_bytes(4, "big") + sei + unit(19) + unit(19)
    assert _hdr_sei(None, None) == b""


@needs_ffmpeg
@pytest.mark.asyncio
async def test_ten_bit_render_keeps_depth_outside_the_zone(tmp_path):
    source = _make10(tmp_path / "in.mp4")
    result = await _render(source, tmp_path, quality="max")
    codec, pixel_format, _, data = _side_data(result)
    assert (codec, pixel_format, data) == ("hevc", "yuv420p10le", {})
    with av.open(result) as container:
        assert container.streams.video[0].codec_context.codec_tag == "hvc1"
    before, after = (dict(iter_deep_frames(p)) for p in (source, result))
    assert len(before) == len(after) == 120
    luma = [np.abs(after[i].planes[0].astype(int) - before[i].planes[0]) for i in (10, 90)]
    # The cue is on frame 90 but not on frame 10.
    x, y, w, h = calculate_text_roi("Hello there", 320, 180, BlurSettings(y=120, font_size=30))
    zone = [d[y : y + h, x : x + w].mean() for d in luma]
    assert zone[1] > 5 * zone[0]
    # The blur fades out over the feather above the zone.
    reach = BlurSettings().feather
    assert max(luma[0].mean(), luma[1][: y - reach - 2].mean()) < 4


@needs_ffmpeg
@pytest.mark.asyncio
@pytest.mark.parametrize("ext", ["mkv", "mp4"])
async def test_hdr10_metadata_survives(tmp_path, ext):
    source = _make10(tmp_path / f"in.{ext}", "-x265-params", HDR, codec=("-c:v", "libx265", "-preset", "ultrafast"))
    expected = _side_data(source)
    assert len(expected[3]) == 2
    assert _side_data(await _render(source, tmp_path)) == expected


@needs_ffmpeg
@pytest.mark.asyncio
async def test_variable_rate_ten_bit(tmp_path):
    source = _make10(tmp_path / "in.mkv", *VFR, rate=60)
    result = await _render(source, tmp_path)
    assert np.allclose(_frame_times(source), _frame_times(result), atol=0.002)


@needs_ffmpeg
@pytest.mark.asyncio
async def test_ten_bit_avi_renders_to_mkv(tmp_path):
    result = await _render(_make10(tmp_path / "in.avi"), tmp_path)
    assert result.endswith(".mkv") and _side_data(result)[:2] == ("hevc", "yuv420p10le")
