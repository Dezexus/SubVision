import functools
import logging
import shutil
import subprocess
import tempfile
from fractions import Fraction
from typing import List, Optional, Tuple

import av
import numpy as np

logger = logging.getLogger(__name__)

_NVENC_OPTIONS = {"preset": "p6", "tune": "hq"}
_X264_OPTIONS = {"preset": "veryfast"}
# Constant quality per level: lower is better and larger.
# NVENC quietly caps the bitrate unless told otherwise, which made levels above
# normal look almost the same, so they lift the cap.
_NVENC_UNCAPPED = {"b": "0", "maxrate": "100M", "bufsize": "200M"}
_NVENC_QUALITY = {"normal": {"cq": "23"}, "high": {"cq": "19", **_NVENC_UNCAPPED}, "max": {"cq": "16", **_NVENC_UNCAPPED}}
_X264_CRF = {"normal": "21", "high": "18", "max": "15"}

# Fine enough to keep the timestamps of any source container.
_TIME_BASE = Fraction(1, 90000)


@functools.lru_cache(maxsize=1)
def _ffmpeg_cli_has_nvenc() -> bool:
    """Probe once whether the system ffmpeg can actually encode with NVENC.

    Stock PyAV wheels bundle an ffmpeg without NVENC, while the worker image's
    system ffmpeg has it. Listing the encoder is not enough: it needs a GPU and
    a driver at runtime, so encode a single frame.
    """
    if shutil.which("ffmpeg") is None:
        return False
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=black:s=256x256:d=0.1",
        "-frames:v",
        "1",
        "-c:v",
        "h264_nvenc",
        "-f",
        "null",
        "-",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        logger.info("ffmpeg NVENC probe failed: %s", e)
        return False
    if result.returncode != 0:
        logger.info("ffmpeg NVENC probe failed: %s", result.stderr.decode(errors="replace").strip()[-500:])
        return False
    return True


def _resolve_encoder(requested: str) -> Tuple[str, str]:
    """Return (backend, encoder) where backend is "pyav" or "ffmpeg"."""
    if requested in ("auto", "nvenc"):
        if "h264_nvenc" in av.codecs_available:
            return "pyav", "h264_nvenc"
        if _ffmpeg_cli_has_nvenc():
            return "ffmpeg", "h264_nvenc"
        logger.info("h264_nvenc unavailable in PyAV and system ffmpeg; using libx264")
    return "pyav", "libx264"


class AsyncVideoWriter:
    """Writes BGR frames to a video file.

    Encoding runs in-thread to avoid PyAV cross-thread deadlocks and RAM spikes
    from buffering full-resolution frames. When PyAV lacks NVENC but the system
    ffmpeg has it, frames are piped to an ffmpeg subprocess instead.

    With ``variable_rate`` every frame keeps the time given to ``write``;
    otherwise frames are spaced evenly at ``fps``.
    """

    _pipe = None

    def __init__(
        self,
        path: str,
        fps: float,
        size: Tuple[int, int],
        encoder: str = "auto",
        quality: str = "normal",
        variable_rate: bool = False,
    ):
        self.path = path
        self.size = size
        self._closed = False
        self._proc: Optional[subprocess.Popen] = None
        self._stderr = None
        self._variable_rate = variable_rate
        backend, selected_encoder = _resolve_encoder(encoder)
        safe_fps = Fraction(fps).limit_denominator(100000)

        if backend == "ffmpeg":
            self._open_ffmpeg(safe_fps, selected_encoder, quality)
        else:
            self.container = av.open(path, "w")
            self.stream = self.container.add_stream(selected_encoder, rate=safe_fps)
            self.stream.width = size[0]
            self.stream.height = size[1]
            self.stream.pix_fmt = "yuv420p"
            if selected_encoder == "h264_nvenc":
                self.stream.options = {**_NVENC_OPTIONS, **_NVENC_QUALITY[quality]}
            else:
                self.stream.options = {**_X264_OPTIONS, "crf": _X264_CRF[quality]}
            if variable_rate:
                self.stream.codec_context.time_base = _TIME_BASE

        logger.info(
            "VideoWriter ready: %s (%s, %s quality) %dx%d @ %s%s",
            selected_encoder,
            backend,
            quality,
            size[0],
            size[1],
            safe_fps,
            " average, variable" if variable_rate else "",
        )

    def _open_ffmpeg(self, fps: Fraction, encoder: str, quality: str) -> None:
        width, height = self.size
        cmd: List[str] = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
        if self._variable_rate:
            # Raw video carries no timestamps; NUT does.
            cmd.extend(["-f", "nut", "-i", "pipe:0", "-vsync", "passthrough", "-enc_time_base", "-1"])
        else:
            cmd.extend(["-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}"])
            cmd.extend(["-r", f"{fps.numerator}/{fps.denominator}", "-i", "pipe:0"])
        cmd.extend(["-c:v", encoder, "-pix_fmt", "yuv420p"])
        for key, value in {**_NVENC_OPTIONS, **_NVENC_QUALITY[quality]}.items():
            cmd.extend([f"-{key}:v", value])
        cmd.append(self.path)
        # stderr goes to a file so a chatty ffmpeg can never block on a full pipe.
        self._stderr = tempfile.TemporaryFile()
        self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self._stderr)
        if self._variable_rate:
            self._pipe = av.open(self._proc.stdin, "w", format="nut")
            stream = self._pipe.add_stream("rawvideo", rate=fps)
            stream.width, stream.height, stream.pix_fmt = width, height, "bgr24"
            stream.codec_context.time_base = _TIME_BASE
            self._pipe_stream = stream

    def _ffmpeg_error(self, prefix: str) -> RuntimeError:
        details = ""
        if self._stderr is not None:
            self._stderr.seek(0)
            details = self._stderr.read().decode("utf-8", errors="replace").strip()[-2000:]
        return RuntimeError(f"{prefix}: {details}" if details else prefix)

    def _timed_frame(self, frame: np.ndarray, time: float) -> av.VideoFrame:
        av_frame = av.VideoFrame.from_ndarray(frame, format="bgr24")
        if self._variable_rate:
            av_frame.pts = round(time * _TIME_BASE.denominator)
            av_frame.time_base = _TIME_BASE
        return av_frame

    def write(self, frame: np.ndarray, time: float = 0.0):
        """Encode and mux a single BGR frame shown at ``time`` seconds (variable rate only)."""
        if self._closed:
            raise RuntimeError("Writer is closed")
        if self._proc is not None:
            try:
                if self._pipe is not None:
                    for packet in self._pipe_stream.encode(self._timed_frame(frame, time)):
                        self._pipe.mux(packet)
                else:
                    self._proc.stdin.write(np.ascontiguousarray(frame).tobytes())
            except OSError as e:
                self._proc.wait()
                raise self._ffmpeg_error(f"ffmpeg encoder exited with code {self._proc.returncode}") from e
            return
        for packet in self.stream.encode(self._timed_frame(frame, time)):
            self.container.mux(packet)

    def close(self):
        """Flush encoder and close the output."""
        if self._closed:
            return
        self._closed = True
        if self._proc is not None:
            try:
                try:
                    if self._pipe is not None:
                        self._pipe.close()
                    self._proc.stdin.close()
                except OSError:
                    pass
                self._proc.wait()
                if self._proc.returncode != 0:
                    raise self._ffmpeg_error(f"ffmpeg encoder exited with code {self._proc.returncode}")
            finally:
                if self._stderr is not None:
                    self._stderr.close()
            return
        try:
            for packet in self.stream.encode():
                self.container.mux(packet)
        finally:
            self.container.close()
