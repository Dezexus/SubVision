from typing import Any

from subvision.domain.models import BlurSettings, RenderConfig
from subvision.rendering.effects.blur import BlurEffect
from subvision.rendering.effects.inpainting import InpaintEffect
from subvision.rendering.effects.interface import Effect


def build_effect(settings: BlurSettings) -> Effect:
    # One of the two, never both: InpaintEffect blurs its own band, and a blur over the
    # whole zone would smear the background it has reconstructed.
    return InpaintEffect(settings) if settings.mode == "hybrid" else BlurEffect(settings)


def build_track_effects(config: RenderConfig) -> list[tuple[Effect, list[dict[str, Any]]]]:
    """One effect per subtitle track, with the track's subtitles: each region has its own position, size and mode."""
    by_track: dict[int, list[dict[str, Any]]] = {}
    for sub in config.subtitles:
        by_track.setdefault(int(sub.get("track") or 0), []).append(sub)
    return [(build_effect(config.settings_for_track(track)), subs) for track, subs in sorted(by_track.items())]
