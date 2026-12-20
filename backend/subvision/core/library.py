"""Videos in a read-only folder of the user, opened without a browser upload."""

import os

from subvision.core.constants import ALLOWED_VIDEO_EXTENSIONS
from subvision.domain.models import LibraryFile

# A shared Windows folder is slow to walk from Docker, so big trees are cut.
_MAX_DEPTH = 3
_MAX_FILES = 500


def _is_video(name: str) -> bool:
    return not name.startswith(".") and os.path.splitext(name)[1].lower() in ALLOWED_VIDEO_EXTENSIONS


def list_library(root: str) -> list[LibraryFile] | None:
    """Videos under ``root``, newest first; None if the folder does not exist."""
    if not os.path.isdir(root):
        return None
    found: list[LibraryFile] = []
    for folder, dirs, names in os.walk(root):
        relative = os.path.relpath(folder, root)
        depth = 0 if relative == "." else relative.count(os.sep) + 1
        dirs[:] = [] if depth >= _MAX_DEPTH else [d for d in dirs if not d.startswith(".")]
        for name in filter(_is_video, names):
            path = os.path.join(folder, name)
            try:
                info = os.stat(path)
            except OSError:
                continue
            found.append(LibraryFile(path=os.path.relpath(path, root).replace(os.sep, "/"), size=info.st_size, modified=info.st_mtime))
    return sorted(found, key=lambda f: f.modified, reverse=True)[:_MAX_FILES]


def resolve_library_path(root: str, path: str) -> str | None:
    """Real path of a library video, or None if it is missing, not a video, or outside ``root``."""
    if "\0" in path:
        return None
    real_root = os.path.realpath(root)
    target = os.path.realpath(os.path.join(real_root, path))
    if not target.startswith(os.path.join(real_root, "")) or not _is_video(os.path.basename(target)) or not os.path.isfile(target):
        return None
    return target
