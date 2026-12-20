"""Build-time check of the worker image: the GPU libraries must fit an RTX 50xx.

A mismatch does not crash the worker. It shows up later as slow or wrong OCR, so
the image build fails instead.
"""

import ctypes.util
import importlib.metadata
import subprocess

cublas = importlib.metadata.version("nvidia-cublas-cu12")
assert cublas.startswith("12.9"), f"CUDA libraries downgraded: cublas {cublas}"

for library in ("cublas", "cudnn"):
    assert ctypes.util.find_library(library), f"lib{library} is not in the loader path"

encoders = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, check=True).stdout
assert "h264_nvenc" in encoders and "hevc_nvenc" in encoders, "ffmpeg has no NVENC encoders"

print("cublas", cublas)
