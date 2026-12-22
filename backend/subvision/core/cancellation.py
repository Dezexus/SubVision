from typing import Protocol

from subvision.core.exceptions import TaskCancelledError


class CancellationToken(Protocol):
    def is_cancelled_sync(self) -> bool: ...


def raise_if_cancelled(token: CancellationToken) -> None:
    """The one way a job stops: every pipeline raises ``TaskCancelledError``."""
    if token.is_cancelled_sync():
        raise TaskCancelledError("Job cancelled by user.")
