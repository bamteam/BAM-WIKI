import gpu


def _set_gpu_state(method_name, *args):
    try:
        getattr(gpu.state, method_name)(*args)
    except Exception:
        pass


def begin_overlay_2d_gpu_state(blend='ALPHA'):
    _set_gpu_state("depth_test_set", 'NONE')
    _set_gpu_state("depth_mask_set", False)
    _set_gpu_state("blend_set", blend)


def end_overlay_2d_gpu_state():
    _set_gpu_state("blend_set", 'NONE')
    _set_gpu_state("depth_mask_set", True)
    _set_gpu_state("depth_test_set", 'NONE')


__all__ = [
    "begin_overlay_2d_gpu_state",
    "end_overlay_2d_gpu_state",
]
