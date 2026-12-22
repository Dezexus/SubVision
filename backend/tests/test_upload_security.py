import os
import time
from unittest.mock import AsyncMock

import pytest

from subvision import main
from subvision.core import cleanup
from subvision.core.config import settings
from subvision.core.storage import StorageManager

BAD_NAMES = ["../evil.py", "../../subvision/main.py", "/etc/evil", "..\\evil.py", "C:\\evil.mp4", ".gitkeep", "a.mp4\n"]


async def _send_chunk(client, upload_id, part=1, data=b"x"):
    return await client.post("/api/video/upload/chunk", data={"upload_id": upload_id, "part_number": str(part)}, files={"file": ("c", data)})


@pytest.mark.asyncio
@pytest.mark.parametrize("name", BAD_NAMES)
async def test_paths_are_rejected_everywhere(client, monkeypatch, name):
    save, complete = AsyncMock(), AsyncMock()
    monkeypatch.setattr("subvision.api.routers.video.storage_manager.save_chunk", save)
    monkeypatch.setattr("subvision.api.routers.video.storage_manager.complete_local_upload", complete)

    assert (await _send_chunk(client, name)).status_code == 400
    body = {"filename": name, "upload_id": name, "total_chunks": 1}
    assert (await client.post("/api/video/upload/complete", json=body)).status_code == 400
    assert (await client.post("/api/process/start", json={"filename": name, "client_id": "c"})).status_code == 400
    render = {"filename": name, "client_id": "c", "subtitles": [], "blur_settings": {}}
    assert (await client.post("/api/process/render_blur", json=render)).status_code == 400
    save.assert_not_called()
    complete.assert_not_called()


@pytest.mark.asyncio
async def test_chunk_needs_an_open_upload_and_valid_size(client, monkeypatch):
    save = AsyncMock(return_value=True)
    monkeypatch.setattr("subvision.api.routers.video.storage_manager.save_chunk", save)
    redis = main.app.state.redis

    redis.exists = AsyncMock(return_value=0)
    assert (await _send_chunk(client, "a.mp4")).status_code == 404

    redis.exists = AsyncMock(return_value=1)
    assert (await _send_chunk(client, "a.mp4", part=0)).status_code == 400
    too_far = settings.max_upload_size // settings.upload_chunk_size + 2
    assert (await _send_chunk(client, "a.mp4", part=too_far)).status_code == 413
    save.assert_not_called()
    assert (await _send_chunk(client, "a.mp4", part=2)).status_code == 200
    save.assert_awaited_once_with("a.mp4", b"x", settings.upload_chunk_size)


@pytest.mark.asyncio
async def test_storage_itself_refuses_to_escape(upload_dir, tmp_path):
    storage = StorageManager(upload_dir=upload_dir)
    with pytest.raises(ValueError):
        await storage.save_chunk("../../evil.py", b"x", 0)
    with pytest.raises(ValueError):
        await storage.delete_file("../keep.txt")
    assert not (tmp_path / "evil.py").exists()


@pytest.mark.asyncio
async def test_retention_spares_recent_busy_and_hidden_files(upload_dir, monkeypatch):
    storage = StorageManager(upload_dir=upload_dir)
    old = time.time() - 8 * 86400
    for name in ("old.mp4", "busy.mp4", "reused.mp4", "new.mp4", ".gitkeep", ".temp/part.mp4"):
        path = os.path.join(upload_dir, name)
        open(path, "wb").close()
        if name != "new.mp4":
            os.utime(path, (old, old))
    storage.touch("reused.mp4")
    storage.touch("missing.mp4")

    redis = AsyncMock()
    redis.exists = AsyncMock(side_effect=lambda key: int(key == "pending_jobs:busy.mp4"))
    monkeypatch.setattr(cleanup, "storage_manager", storage)

    monkeypatch.setattr(settings, "file_retention_days", 0)
    assert await cleanup.remove_expired_files(redis) == []
    monkeypatch.setattr(settings, "file_retention_days", 7)
    assert await cleanup.remove_expired_files(redis) == ["old.mp4"]
    assert sorted(os.listdir(upload_dir)) == [".gitkeep", ".temp", "busy.mp4", "new.mp4", "reused.mp4"]
    assert os.listdir(os.path.join(upload_dir, ".temp")) == ["part.mp4"]
