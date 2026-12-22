from fastapi import HTTPException

from subvision.core.storage import storage_manager
from subvision.core.utils import validate_filename


def get_video_path(filename: str) -> str:
    """Path of a stored video by the name a client sent; 400 for a bad name, 404 if it is gone."""
    path = storage_manager.source_path(validate_filename(filename))
    if path is None:
        raise HTTPException(status_code=404, detail="Video file not found in local storage.")
    return path
