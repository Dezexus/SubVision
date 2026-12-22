import re


def format_eta(seconds: float) -> str:
    """Remaining time as MM:SS."""
    whole = max(0, int(seconds))
    return f"{whole // 60:02d}:{whole % 60:02d}"


class InvalidFilenameError(ValueError):
    """A client-supplied storage filename that must not reach the filesystem."""


def validate_filename(filename: str) -> str:
    """Return the name unchanged if it is a plain file name, else raise.

    Paths are rejected rather than reduced to their last part, so a traversal
    attempt never silently maps to some other stored file.
    """
    if not filename or filename.startswith(".") or ".." in filename:
        raise InvalidFilenameError("Invalid filename")
    if not re.fullmatch(r"[a-zA-Z0-9._\- ]+", filename):
        raise InvalidFilenameError("Filename contains forbidden characters")
    if len(filename) > 255:
        raise InvalidFilenameError("Filename too long")
    return filename
