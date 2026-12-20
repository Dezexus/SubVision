import os
import time
from unittest.mock import AsyncMock

import av
import numpy as np
import pytest

from subvision import main
from subvision.core.config import settings
from subvision.core.library import list_library, resolve_library_path
from subvision.core.storage import StorageManager


def _write_video(path):
    with av.open(str(path), "w") as out:
        stream = out.add_stream("mpeg4", rate=25)
        context = stream.codec_context
        context.width, context.height, context.pix_fmt = 64, 48, "yuv420p"
        for _ in range(5):
            out.mux(stream.encode(av.VideoFrame.from_ndarray(np.zeros((48, 64, 3), np.uint8), format="bgr24")))
        out.mux(stream.encode())


@pytest.fixture
def library(tmp_path, upload_dir, monkeypatch):
    root = tmp_path / "library"
    (root / "Сезон 1").mkdir(parents=True)
    monkeypatch.setattr(settings, "library_dir", str(root))
    monkeypatch.setattr("subvision.api.routers.video.storage_manager", StorageManager(upload_dir=upload_dir))
    monkeypatch.setattr("subvision.api.routers.video.get_video_path", lambda name: os.path.join(upload_dir, name))
    main.app.state.redis.setex = AsyncMock()
    return root


def test_listing_has_only_videos_newest_first(tmp_path):
    assert list_library(str(tmp_path / "missing")) is None
    old = time.time() - 100
    for name in ("a.mp4", "notes.txt", ".hidden.mp4", "sub/b.MKV", "1/2/3/deep.mp4", "1/2/3/4/too_deep.mp4"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"123")
    os.utime(tmp_path / "a.mp4", (old, old))
    files = list_library(str(tmp_path))
    assert {f.path for f in files} == {"a.mp4", "sub/b.MKV", "1/2/3/deep.mp4"}
    assert files[-1].path == "a.mp4" and files[-1].size == 3


def test_only_videos_inside_the_library_resolve(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    (root / "a.mp4").touch()
    (root / "a.txt").touch()
    (tmp_path / "library2.mp4").touch()
    outside = tmp_path / "secret.mp4"
    outside.touch()
    assert resolve_library_path(str(root), "a.mp4") == os.path.realpath(root / "a.mp4")
    for bad in ("../secret.mp4", "../library2.mp4", str(outside), "a.txt", "missing.mp4", "", ".", "a.mp4\0"):
        assert resolve_library_path(str(root), bad) is None, bad


@pytest.mark.asyncio
async def test_open_copies_and_keeps_the_original(client, library, upload_dir):
    source = library / "Сезон 1" / "Серия 1.mp4"
    _write_video(source)
    old = time.time() - 30 * 86400
    os.utime(source, (old, old))

    listing = (await client.get("/api/video/library")).json()
    assert listing["available"] and [f["path"] for f in listing["files"]] == ["Сезон 1/Серия 1.mp4"]

    response = await client.post("/api/video/library/open", json={"path": "Сезон 1/Серия 1.mp4"})
    assert response.status_code == 200
    meta = response.json()
    assert meta["original_filename"] == "Серия 1.mp4" and meta["total_frames"] == 5
    stored = os.path.join(upload_dir, meta["filename"])
    assert open(stored, "rb").read() == source.read_bytes()
    # An old original must not make the copy expire at the next cleanup.
    assert os.path.getmtime(stored) > time.time() - 60


@pytest.mark.asyncio
async def test_open_rejects_outside_and_broken_files(client, library, upload_dir):
    (library / "broken.mp4").write_bytes(b"not a video")
    assert (await client.post("/api/video/library/open", json={"path": "../x.mp4"})).status_code == 404
    assert (await client.post("/api/video/library/open", json={"path": "broken.mp4"})).status_code == 400
    assert [n for n in os.listdir(upload_dir) if n.endswith(".mp4")] == []
    assert (library / "broken.mp4").exists()
