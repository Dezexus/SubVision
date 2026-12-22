from contextlib import AbstractContextManager
from typing import Protocol

from subvision.core.cancellation import CancellationToken

__all__ = ["Reporter", "Storage", "CancellationToken"]


class Reporter(Protocol):
    def log(self, message: str) -> None: ...
    def progress(self, current: int, total: int, eta: str) -> None: ...


class Storage(Protocol):
    def source_path(self, key: str) -> str | None: ...
    def work_dir(self) -> AbstractContextManager[str]: ...
    def publish(self, src: str, key: str) -> None: ...

