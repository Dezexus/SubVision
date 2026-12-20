import gc


def release_paddle_gpu_memory() -> None:
    """Release cached ML allocations, so a render has the VRAM for NVENC."""
    try:
        import paddle

        if paddle.is_compiled_with_cuda():
            paddle.device.cuda.empty_cache()
    except Exception:
        pass
    gc.collect()
