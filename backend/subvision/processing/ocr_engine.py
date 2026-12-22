import logging
import threading
from collections import OrderedDict
from typing import Any
import numpy as np

logger = logging.getLogger(__name__)

_MAX_ENGINE_CACHE = 3


# Images per OCR call; callers collect this many before asking for results.
OCR_BATCH = 8


class PaddleWrapper:
    DET_PARAMS = {
        "text_det_limit_side_len": 2500,
        "text_det_limit_type": "max",
        "text_det_thresh": 0.3,
        "text_det_box_thresh": 0.6,
        "text_det_unclip_ratio": 1.5,
        "text_recognition_batch_size": OCR_BATCH,
    }

    def __init__(self, lang: str = "en", use_gpu: bool = True) -> None:
        self.use_gpu = use_gpu
        self.lang = lang
        self._inference_lock = threading.Lock()
        self._batch_size = int(self.DET_PARAMS["text_recognition_batch_size"])
        self.device = self._select_device()

        try:
            from paddleocr import PaddleOCR

            logging.getLogger("ppocr").setLevel(logging.ERROR)
        except ImportError:
            raise ImportError("PaddleOCR is not installed.")

        self.ocr = PaddleOCR(
            lang=lang,
            device=self.device,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            **self.DET_PARAMS,
        )

    def _select_device(self) -> str:
        try:
            import paddle
        except ImportError:
            return "cpu"

        if not self.use_gpu:
            return "cpu"

        try:
            if paddle.is_compiled_with_cuda():
                return "gpu"
        except Exception as e:
            logging.warning("Failed to detect Paddle CUDA support, falling back to CPU: %s", e)
        return "cpu"

    def _predict_one(self, frame: np.ndarray) -> Any:
        try:
            return list(self.ocr.predict(np.ascontiguousarray(frame)))
        except Exception as e:
            logger.error("OCR inference failed for frame: %s", e)
            return None

    def predict_batch(self, frames: list[np.ndarray]) -> list[Any]:
        """One result per image, None where inference failed."""
        if not frames:
            return []

        results: list[Any] = []
        with self._inference_lock:
            for start in range(0, len(frames), self._batch_size):
                chunk = frames[start : start + self._batch_size]
                try:
                    found = list(self.ocr.predict([np.ascontiguousarray(frame) for frame in chunk]))
                    if len(found) != len(chunk):
                        raise RuntimeError(f"expected {len(chunk)} results, got {len(found)}")
                    results.extend([result] for result in found)
                except Exception as e:
                    logger.warning("OCR of a batch failed, retrying frame by frame: %s", e)
                    results.extend(self._predict_one(frame) for frame in chunk)
        return results

    @staticmethod
    def parse_results(result_list: Any, conf_thresh: float) -> tuple[str, float]:
        """Text and lowest confidence of a ``predict_batch`` result. Paddle already returns the lines in reading order."""
        if not result_list or not result_list[0]:
            return "", 0.0
        result = result_list[0]
        found = [(str(text).strip(), float(score)) for text, score in zip(result["rec_texts"], result["rec_scores"], strict=True)]
        kept = [(text, score) for text, score in found if text and score >= conf_thresh]
        if not kept:
            return "", 0.0
        return " ".join(text for text, _ in kept), min(score for _, score in kept)


def text_lines(result_list: Any, conf_thresh: float) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Lines of a ``predict_batch`` result that ``parse_results`` keeps, with their [x, y, w, h] in the image."""
    if not result_list or not result_list[0]:
        return []
    result = result_list[0]
    lines = []
    for text, score, box in zip(result["rec_texts"], result["rec_scores"], result.get("rec_boxes", ()), strict=False):
        text = str(text).strip()
        if text and float(score) >= conf_thresh:
            x0, y0, x1, y1 = (int(v) for v in box)
            lines.append((text, (x0, y0, x1 - x0, y1 - y0)))
    return lines


_engine_lock = threading.Lock()
_engines: OrderedDict[tuple[str, bool], PaddleWrapper] = OrderedDict()


def get_paddle_engine(lang: str = "en", use_gpu: bool = True) -> PaddleWrapper:
    """Retrieve or create thread-safe OCR engine with LRU cache."""
    key = (lang, use_gpu)
    with _engine_lock:
        if key in _engines:
            _engines.move_to_end(key)
            return _engines[key]

        while len(_engines) >= _MAX_ENGINE_CACHE:
            _engines.popitem(last=False)

        engine = PaddleWrapper(lang=lang, use_gpu=use_gpu)
        _engines[key] = engine
        return engine
