from typing import Any, Protocol

import numpy as np

from subvision.core.cancellation import CancellationToken

__all__ = ["CancellationToken", "OCREngine", "OCRReporter"]


class OCREngine(Protocol):
    def predict_batch(self, frames: list[np.ndarray]) -> list[Any]:
        """One result per image, None where inference failed."""
        ...


class OCRReporter(Protocol):
    def log(self, message: str) -> None: ...
    def progress(self, current: int, total: int, eta: str) -> None: ...
    def subtitle(self, item: dict[str, Any]) -> None: ...
    def subtitles_replace(self, items: list[dict[str, Any]]) -> None: ...
