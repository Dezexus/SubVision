"""Run the cv2.cuda denoise directly, bypassing the silent CPU fallback.

This only runs where OpenCV has CUDA and a GPU (the worker container):
    docker exec -w /app/backend subvision_worker python -m pytest tests/test_cuda_paths.py
"""

import cv2
import numpy as np
import pytest

from subvision.core.gpu_utils import has_cuda

pytestmark = pytest.mark.skipif(not has_cuda(), reason="needs OpenCV with CUDA and a GPU")


def _image(h=120, w=400):
    rng = np.random.default_rng(0)
    return cv2.GaussianBlur(rng.integers(0, 255, (h, w, 3), dtype=np.uint8), (9, 9), 3)


def test_cuda_denoise_matches_cpu():
    img = _image()
    gpu = cv2.cuda_GpuMat()
    gpu.upload(img)
    out = cv2.cuda.fastNlMeansDenoisingColored(gpu, 5.0, 5.0, search_window=21, block_size=7).download()
    ref = cv2.fastNlMeansDenoisingColored(img, None, 5.0, 5.0, 7, 21)
    assert out.shape == img.shape
    assert np.abs(out.astype(int) - ref.astype(int)).mean() < 4
