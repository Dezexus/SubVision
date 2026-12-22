from typing import Any

ConfigType = dict[str, int | float | bool]

DEFAULT_CONFIG: ConfigType = {
    "step": 3,
    "min_conf": 85,
    "smart_skip": True,
    "motion_mse_thresh": 22.0,
    "gap_tolerance": 3,
    "min_event_frames_mult": 1.5,
}

SUPPORTED_LANGUAGES: list[dict[str, str]] = [
    {"code": "en", "name": "English"},
    {"code": "ru", "name": "Russian"},
    {"code": "ch", "name": "Chinese"},
    {"code": "fr", "name": "French"},
    {"code": "german", "name": "German"},
    {"code": "korean", "name": "Korean"},
    {"code": "japan", "name": "Japanese"},
    {"code": "es", "name": "Spanish"},
]


def resolve_config(params: dict[str, Any]) -> ConfigType:
    """Default OCR parameters with the overrides of a request."""
    return {key: default if params.get(key) is None else params[key] for key, default in DEFAULT_CONFIG.items()}
