import asyncio
import logging
import os
from typing import List, Optional

from subvision.rendering.interfaces import CancellationToken

logger = logging.getLogger(__name__)


class FFmpegTranscoder:
    """Handles video multiplexing and asynchronous command execution."""

    @staticmethod
    async def run_cmd(cmd: List[str], cancel: Optional[CancellationToken] = None) -> None:
        """Execute FFmpeg asynchronously without hiding its diagnostics."""
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        stderr_task = asyncio.create_task(process.stderr.read()) if process.stderr else None
        try:
            while True:
                if cancel and cancel.is_cancelled_sync():
                    process.terminate()
                    try:
                        await asyncio.wait_for(process.wait(), timeout=2.0)
                    except asyncio.TimeoutError:
                        process.kill()
                        await process.wait()
                    raise asyncio.CancelledError("Transcoding cancelled")
                try:
                    await asyncio.wait_for(process.wait(), timeout=0.5)
                    break
                except asyncio.TimeoutError:
                    continue
        except asyncio.CancelledError:
            if process.returncode is None:
                process.kill()
                await process.wait()
            if stderr_task:
                await stderr_task
            raise
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()

        stderr = await stderr_task if stderr_task else b""
        if process.returncode != 0:
            details = stderr.decode("utf-8", errors="replace").strip()
            message = f"FFmpeg command failed with code {process.returncode}"
            if details:
                message = f"{message}: {details[-2000:]}"
            raise RuntimeError(message)

    @staticmethod
    async def transcode_with_audio(
        temp_video: str,
        original_video: str,
        output_path: str,
        dar: Optional[float] = None,
        video_offset: float = 0.0,
        cancel: Optional[CancellationToken] = None,
        hevc: bool = False,
    ) -> str:
        """Mux the rendered video with every audio track, the metadata and the chapters of the original.

        Nothing is re-encoded. Audio the output container cannot hold is
        converted to AAC. ``video_offset`` restores a late video start, so the
        sound keeps its original sync.
        """
        logger.info("Muxing video with original audio...")

        def command(audio_codec: List[str]) -> List[str]:
            cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
            if video_offset > 0:
                cmd.extend(["-itsoffset", f"{video_offset:.6f}"])
            cmd.extend(["-i", temp_video, "-i", original_video])
            cmd.extend(["-map", "0:v:0", "-map", "1:a?", "-map_metadata", "1", "-map_chapters", "1"])
            cmd.extend(["-c:v", "copy", *audio_codec])
            if hevc and output_path.lower().endswith((".mp4", ".mov")):
                # Apple players do not open HEVC under ffmpeg's default hev1 tag.
                cmd.extend(["-tag:v", "hvc1"])
            if dar is not None:
                cmd.extend(["-aspect", f"{dar:.6f}"])
            return [*cmd, output_path]

        try:
            await FFmpegTranscoder.run_cmd(command(["-c:a", "copy"]), cancel=cancel)
        except RuntimeError as e:
            logger.warning("Audio could not be copied as is, converting to AAC: %s", e)
            await FFmpegTranscoder.run_cmd(command(["-c:a", "aac", "-b:a", "256k"]), cancel=cancel)

        if os.path.exists(temp_video):
            os.remove(temp_video)

        return output_path
