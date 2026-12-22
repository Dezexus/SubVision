import os
import shutil
import logging
import asyncio
import tempfile
import time
from contextlib import contextmanager, suppress
from collections.abc import Iterator

from subvision.core.config import settings

logger = logging.getLogger(__name__)


class StorageManager:
    """Local filesystem storage with concurrent chunk upload protection."""

    def __init__(self, upload_dir: str) -> None:
        self.upload_dir = upload_dir
        self.temp_dir = os.path.join(upload_dir, ".temp")
        self._locks: dict[str, asyncio.Lock] = {}
        os.makedirs(self.upload_dir, exist_ok=True)
        os.makedirs(self.temp_dir, exist_ok=True)

    @staticmethod
    def _inside(directory: str, filename: str) -> str:
        """Join and refuse anything that is not directly inside ``directory``."""
        root = os.path.realpath(directory)
        path = os.path.realpath(os.path.join(root, filename))
        if os.path.dirname(path) != root:
            raise ValueError(f"Path escapes the storage directory: {filename!r}")
        return path

    def _get_lock(self, filename: str) -> asyncio.Lock:
        if filename not in self._locks:
            self._locks[filename] = asyncio.Lock()
        return self._locks[filename]

    async def save_chunk(self, filename: str, chunk_data: bytes, offset: int) -> bool:
        """Save uploaded chunk bytes to local storage sequentially."""
        if offset < 0 or not chunk_data:
            logger.error("Invalid chunk payload or offset %s for %s", offset, filename)
            return False

        temp_path = self._inside(self.temp_dir, filename)

        def _write_chunk() -> bool:
            if offset > 0 and not os.path.exists(temp_path):
                logger.error("Cannot write offset %s to non-existent file %s", offset, filename)
                return False
            mode = "r+b" if os.path.exists(temp_path) else "w+b"
            with open(temp_path, mode) as f:
                f.seek(offset)
                f.write(chunk_data)
            return True

        lock = self._get_lock(filename)
        async with lock:
            try:
                return await asyncio.to_thread(_write_chunk)
            except Exception as e:
                logger.error("Failed to write chunk for %s at offset %s: %s", filename, offset, e)
                return False

    async def complete_local_upload(self, filename: str) -> bool:
        """Complete upload and move file to main directory."""
        temp_path = self._inside(self.temp_dir, filename)
        final_path = self._inside(self.upload_dir, filename)

        lock = self._get_lock(filename)
        async with lock:
            if not os.path.exists(temp_path):
                logger.error("Temp file missing for completion: %s", filename)
                return False
            try:
                await asyncio.to_thread(shutil.move, temp_path, final_path)
                return True
            except Exception as e:
                logger.error("Failed to finalize upload for %s: %s", filename, e)
                return False
            finally:
                self._locks.pop(filename, None)

    def source_path(self, key: str) -> str | None:
        """Path of a stored file to read in place, or None if it is gone."""
        path = self._inside(self.upload_dir, key)
        return path if os.path.isfile(path) else None

    @contextmanager
    def work_dir(self) -> Iterator[str]:
        """Temporary directory on the same volume as the stored files, so ``publish`` is a rename."""
        with tempfile.TemporaryDirectory(dir=self.temp_dir, prefix="job_") as path:
            yield path

    def publish(self, src: str, key: str) -> None:
        """Move a finished file into storage. It appears under ``key`` only when complete."""
        os.replace(src, self._inside(self.upload_dir, key))

    async def import_file(self, src: str, key: str) -> bool:
        """Copy an outside file into storage. It appears under ``key`` only when complete."""
        temp_path = self._inside(self.temp_dir, key)
        final_path = self._inside(self.upload_dir, key)

        def _import() -> None:
            try:
                # copyfile, not copy2: the original's old mtime would count as expired.
                shutil.copyfile(src, temp_path)
                os.replace(temp_path, final_path)
            except BaseException:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
                raise

        try:
            await asyncio.to_thread(_import)
            return True
        except OSError as e:
            logger.error("Failed to import %s: %s", src, e)
            return False

    async def delete_file(self, filename: str) -> bool:
        """Delete file from storage."""
        file_path = self._inside(self.upload_dir, filename)
        if os.path.exists(file_path):
            try:
                await asyncio.to_thread(os.remove, file_path)
                return True
            except Exception as e:
                logger.error("Failed to delete %s: %s", filename, e)
                return False
        return True

    def touch(self, filename: str) -> None:
        """Mark a stored file as used now; retention counts from its last use."""
        with suppress(FileNotFoundError):
            os.utime(self._inside(self.upload_dir, filename))

    def remove_stale_temp(self, max_age_sec: float) -> None:
        """Delete partial uploads and leftover work directories unused for longer than max_age_sec."""
        cutoff = time.time() - max_age_sec
        with os.scandir(self.temp_dir) as entries:
            for entry in entries:
                try:
                    if entry.stat().st_mtime >= cutoff:
                        continue
                    if entry.is_dir():
                        shutil.rmtree(entry.path, ignore_errors=True)
                    else:
                        os.remove(entry.path)
                except OSError as e:
                    logger.debug("Cleanup skip for %s: %s", entry.path, e)

    def list_expired(self, max_age_sec: float) -> list[str]:
        """Stored files (no directories or dotfiles) unused for longer than max_age_sec."""
        cutoff = time.time() - max_age_sec
        with os.scandir(self.upload_dir) as entries:
            return sorted(e.name for e in entries if e.is_file(follow_symlinks=False) and not e.name.startswith(".") and e.stat().st_mtime < cutoff)


storage_manager = StorageManager(settings.cache_dir)
