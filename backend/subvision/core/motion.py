import cv2
import numpy as np
from subvision.core.constants import MOTION_BLUR_KSIZE, MOTION_MSE_THRESH


def detect_change_absolute(img1: np.ndarray | None, img2: np.ndarray | None, mse_thresh: float | None = None) -> bool:
    """Detect visual changes between frames using Mean Squared Error."""
    threshold = MOTION_MSE_THRESH if mse_thresh is None else mse_thresh
    if img1 is None or img2 is None:
        return True
    if img1.shape != img2.shape:
        return True

    # On the CPU on purpose: for a subtitle strip this takes a fraction of the
    # time needed to upload the two images to the GPU.
    g1 = cv2.cvtColor(img1, cv2.COLOR_BGR2GRAY)
    g2 = cv2.cvtColor(img2, cv2.COLOR_BGR2GRAY)
    b1 = cv2.GaussianBlur(g1, MOTION_BLUR_KSIZE, 0)
    b2 = cv2.GaussianBlur(g2, MOTION_BLUR_KSIZE, 0)

    diff = cv2.absdiff(b1, b2)
    diff_f = diff.astype(np.float32)
    sq_diff = diff_f**2
    mse = np.mean(sq_diff)
    return bool(mse > threshold)
