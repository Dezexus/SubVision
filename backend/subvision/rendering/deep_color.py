"""10-bit frames for sources above 8 bits per channel, HDR included.

Effects work on 8-bit BGR. For a deep source they get an 8-bit copy of the
frame, and only the pixels they change are written back to the original 10-bit
planes. Everything outside the subtitle zone therefore reaches the encoder
untouched, whatever the color space.
"""

import os
import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import av
import cv2
import numpy as np
from av.sidedata.sidedata import Type as SideDataType

PIX_FMT = "yuv420p10le"

# swscale matrix and red/blue luma weights by the color matrix number of the source.
# The wrong matrix would push saturated colors out of BGR, and the zone would fade.
_BT709 = ("ITU709", 0.2126, 0.0722)
_BT601 = ("ITU601", 0.299, 0.114)
_BT2020 = ("BT2020", 0.2627, 0.0593)
_MATRICES = {5: _BT601, 6: _BT601, 9: _BT2020, 10: _BT2020}
_FULL_RANGE = 2
# One 8-bit level is four 10-bit ones.
_FINE_DETAIL = 3
_STRONG_CHANGE = 16

_HEVC_VCL_LIMIT = 32


@dataclass
class DeepFrame:
    planes: tuple[np.ndarray, np.ndarray, np.ndarray]
    # 8-bit BGR copy for the effects.
    preview: np.ndarray
    full_range: bool = False
    matrix: tuple[str, float, float] = _BT709

    def tobytes(self) -> bytes:
        return b"".join(plane.tobytes() for plane in self.planes)

    def to_av(self) -> av.VideoFrame:
        height, width = self.planes[0].shape
        frame = av.VideoFrame(width, height, PIX_FMT)
        for source, target in zip(self.planes, frame.planes, strict=True):
            row = target.line_size // 2
            padded = np.zeros((target.height, row), np.uint16)
            padded[:, : source.shape[1]] = source
            target.update(padded.tobytes())
        return frame


@dataclass(frozen=True)
class ColorInfo:
    """Color description of a deep source, as ffmpeg numbers, plus HDR10 static metadata."""

    primaries: int = 2
    transfer: int = 2
    matrix: int = 2
    range: int = 1
    # HEVC SEI unit with mastering display and light level; empty for SDR.
    hdr_sei: bytes = b""

    @property
    def ffmpeg_options(self) -> list[str]:
        values = {"color_primaries": self.primaries, "color_trc": self.transfer, "colorspace": self.matrix, "color_range": self.range}
        # 0 and 2 mean "not specified".
        return [arg for key, value in values.items() if value and (value != 2 or key == "color_range") for arg in (f"-{key}", str(value))]


def _planes(frame: av.VideoFrame) -> tuple[np.ndarray, ...]:
    return tuple(np.frombuffer(p, np.uint16).reshape(p.height, p.line_size // 2)[:, : p.width].copy() for p in frame.planes)


def iter_deep_frames(video_path: str) -> Iterator[tuple[int, DeepFrame]]:
    with av.open(video_path) as container:
        stream = container.streams.video[0]
        stream.codec_context.thread_type = "AUTO"
        for index, frame in enumerate(container.decode(stream)):
            full_range = int(frame.color_range) == _FULL_RANGE
            matrix = _MATRICES.get(int(frame.colorspace), _BT709)
            preview = frame.to_ndarray(format="bgr24", src_colorspace=matrix[0], src_color_range="JPEG" if full_range else "MPEG")
            if frame.format.name != PIX_FMT:
                # 12-bit and 4:2:2 / 4:4:4 sources.
                frame = frame.reformat(format=PIX_FMT)
            yield index, DeepFrame(_planes(frame), preview, full_range, matrix)


def _to_planes(bgr: np.ndarray, frame: DeepFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """10-bit Y, Cb, Cr of an 8-bit BGR zone, as floats and without range offsets."""
    blue, green, red = cv2.split(bgr.astype(np.float32))
    _, kr, kb = frame.matrix
    luma = kr * red + (1 - kr - kb) * green + kb * blue
    luma_scale, chroma_scale = (1023 / 255, 1023 / 255) if frame.full_range else (876 / 255, 896 / 255)
    size = ((bgr.shape[1] + 1) // 2, (bgr.shape[0] + 1) // 2)
    cb = cv2.resize((blue - luma) / (2 * (1 - kb)), size, interpolation=cv2.INTER_AREA)
    cr = cv2.resize((red - luma) / (2 * (1 - kr)), size, interpolation=cv2.INTER_AREA)
    return luma * luma_scale, cb * chroma_scale, cr * chroma_scale


def apply_effect(frame: DeepFrame, effect: Callable[[np.ndarray], np.ndarray]) -> DeepFrame:
    """Run an 8-bit effect and carry the change it made over to the 10-bit planes."""
    before = frame.preview
    after = effect(before.copy())
    changed = cv2.absdiff(before, after).max(axis=2)
    if not changed.any():
        return frame

    # Even corners, so that the zone covers whole chroma samples.
    x, y, w, h = cv2.boundingRect(changed)
    height, width = changed.shape
    x1, y1 = min(width, (x + w + 1) // 2 * 2), min(height, (y + h + 1) // 2 * 2)
    x, y = x // 2 * 2, y // 2 * 2

    # What the 8-bit copy lost. Small values are the extra precision and stay. Large ones
    # are colors BGR could not hold, mostly on glyph edges: kept, they would show the
    # removed text as a faint outline, so they fade out where the effect is strong.
    strength = np.minimum(changed[y:y1, x:x1].astype(np.float32) / _STRONG_CHANGE, 1)
    strength = cv2.blur(cv2.dilate(strength, np.ones((13, 13), np.uint8)), (9, 9))
    old, new = _to_planes(before[y:y1, x:x1], frame), _to_planes(after[y:y1, x:x1], frame)
    for plane, (old_values, new_values) in enumerate(zip(old, new, strict=True)):
        offset = 512 if plane else (0 if frame.full_range else 64)
        step = 2 if plane else 1
        rows, columns = old_values.shape
        target = frame.planes[plane][y // step : y // step + rows, x // step : x // step + columns]
        lost = target.astype(np.float32) - offset - old_values
        weight = cv2.resize(strength, (columns, rows), interpolation=cv2.INTER_AREA) if plane else strength
        lost += (np.clip(lost, -_FINE_DETAIL, _FINE_DETAIL) - lost) * weight
        values = np.clip(np.rint(new_values + offset + lost), 0, 1023).astype(np.uint16)
        touched = (changed[y:y1, x:x1] > 0).astype(np.float32)
        if plane:
            touched = cv2.resize(touched, (columns, rows), interpolation=cv2.INTER_AREA)
        # Pixels away from the change stay bit-exact.
        np.copyto(target, values, where=(touched > 0) | (weight > 0.5))
    return DeepFrame(frame.planes, after, frame.full_range, frame.matrix)


def _hdr_sei(mastering: bytes | None, light: bytes | None) -> bytes:
    """Prefix SEI NAL unit with HDR10 static metadata, from ffmpeg's side data structs."""
    messages = b""
    if mastering and len(mastering) >= 88:
        v = struct.unpack("22i", mastering[:88])

        def scaled(i: int, unit: int) -> int:
            return round(v[i] * unit / v[i + 1]) if v[i + 1] else 0

        has_primaries, has_luminance = v[20], v[21]
        if has_primaries and has_luminance:
            # ffmpeg stores R, G, B; the SEI wants G, B, R. Then the white point and max/min luminance.
            points = [scaled(i, 50000) for i in (4, 6, 8, 10, 0, 2, 12, 14)]
            messages += bytes([137, 24]) + struct.pack(">8H2I", *points, scaled(18, 10000), scaled(16, 10000))
    if light and len(light) >= 8:
        messages += bytes([144, 4]) + struct.pack(">2H", *(min(v, 65535) for v in struct.unpack("2I", light[:8])))
    if not messages:
        return b""
    escaped, zeros = bytearray(), 0
    for byte in messages + b"\x80":
        if zeros >= 2 and byte <= 3:
            escaped.append(3)
            zeros = 0
        escaped.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes([39 << 1, 1]) + bytes(escaped)


def read_color_info(video_path: str) -> ColorInfo:
    with av.open(video_path) as container:
        stream = container.streams.video[0]
        frame = next(container.decode(stream))
        side_data = {item.type: bytes(item) for item in frame.side_data.values()}
        context = stream.codec_context
        return ColorInfo(
            primaries=int(context.color_primaries),
            transfer=int(context.color_trc),
            matrix=int(context.colorspace),
            range=_FULL_RANGE if int(context.color_range) == _FULL_RANGE else 1,
            hdr_sei=_hdr_sei(side_data.get(SideDataType.MASTERING_DISPLAY_METADATA), side_data.get(SideDataType.CONTENT_LIGHT_LEVEL)),
        )


def _with_sei(data: bytes, sei: bytes) -> bytes:
    """Insert the SEI before the first picture slice of a length-prefixed HEVC packet."""
    position = 0
    while position + 5 <= len(data):
        if (data[position + 4] >> 1) & 0x3F < _HEVC_VCL_LIMIT:
            break
        position += 4 + int.from_bytes(data[position : position + 4], "big")
    return data[:position] + len(sei).to_bytes(4, "big") + sei + data[position:]


def add_hdr_metadata(path: str, sei: bytes) -> None:
    """Write HDR10 static metadata into an HEVC file. NVENC in ffmpeg before 8 drops it."""
    root, ext = os.path.splitext(path)
    tagged = f"{root}.hdr{ext}"
    with av.open(path) as source, av.open(tagged, "w") as out:
        stream_in = source.streams.video[0]
        stream_out = out.add_stream_from_template(stream_in)
        for packet in source.demux(stream_in):
            if packet.size == 0:
                continue
            if packet.is_keyframe:
                tagged_packet = av.Packet(_with_sei(bytes(packet), sei))
                tagged_packet.pts, tagged_packet.dts = packet.pts, packet.dts
                tagged_packet.time_base, tagged_packet.is_keyframe = packet.time_base, True
                tagged_packet.duration = packet.duration
                packet = tagged_packet
            packet.stream = stream_out
            out.mux(packet)
    os.replace(tagged, path)
