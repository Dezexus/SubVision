import os

import pytest

from subvision.core.storage import StorageManager


@pytest.mark.asyncio
async def test_chunk_upload_and_complete(upload_dir):
    storage = StorageManager(upload_dir=upload_dir)
    data = b"hello world chunk data"

    ok = await storage.save_chunk("video.mp4", data, 0)
    assert ok is True

    ok = await storage.complete_local_upload("video.mp4")
    assert ok is True

    with open(storage.source_path("video.mp4"), "rb") as f:
        assert f.read() == data


@pytest.mark.asyncio
async def test_delete_missing_file_returns_true(upload_dir):
    storage = StorageManager(upload_dir=upload_dir)
    assert await storage.delete_file("nonexistent.mp4") is True


def test_source_path_of_missing_file_is_none(upload_dir):
    assert StorageManager(upload_dir=upload_dir).source_path("missing.mp4") is None


def test_result_is_moved_out_of_the_work_dir(upload_dir):
    storage = StorageManager(upload_dir=upload_dir)
    for content in ("first", "second"):
        with storage.work_dir() as work:
            result = os.path.join(work, "out.mp4")
            with open(result, "w") as f:
                f.write(content)
            storage.publish(result, "out.mp4")
        with open(storage.source_path("out.mp4")) as f:
            assert f.read() == content
    assert os.listdir(storage.temp_dir) == []


def test_publish_stays_inside_storage(upload_dir, tmp_path):
    storage = StorageManager(upload_dir=upload_dir)
    (tmp_path / "x").write_text("x")
    with pytest.raises(ValueError):
        storage.publish(str(tmp_path / "x"), "../escaped.mp4")
