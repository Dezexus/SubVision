from typing import Any, Literal

from pydantic import BaseModel, Field


class BlurSettings(BaseModel):
    """Configuration for the blur rendering process."""

    mode: Literal["blur", "hybrid"] = "hybrid"
    # Take each cue's zone from where its text was recognised. Cues without that
    # (imported or added by hand) use the position and size below.
    fit_text: bool = True
    # Margin around the recognised text in px.
    fit_padding: int = 8
    y: int = 912
    # Which edge of the zone stays put as cue text length changes. Matches how
    # the burned-in text is aligned: left-aligned text grows to the right.
    align: Literal["center", "left", "right"] = "center"
    # Horizontal position of that anchor (zone center, left or right edge),
    # as a shift from the frame center in px.
    x_offset: int = 0
    font_size: int = 30
    sigma: int = 15
    feather: int = 40
    width_multiplier: float = 1.0
    height_multiplier: float = 1.5
    encoder: str = "auto"
    # Output quality. One value per video: the render reads it from the first track.
    quality: Literal["normal", "high", "max"] = "normal"


class RenderConfig(BaseModel):
    """A render job: what the API accepts and the worker runs."""

    filename: str
    client_id: str
    subtitles: list[dict[str, Any]]
    blur_settings: BlurSettings
    # Per-track settings indexed by subtitle `track`; tracks past the end use blur_settings.
    track_blur_settings: list[BlurSettings] = Field(default_factory=list)
    original_filename: str | None = None

    def settings_for_track(self, track: int) -> BlurSettings:
        if 0 <= track < len(self.track_blur_settings):
            return self.track_blur_settings[track]
        return self.blur_settings


class PreviewCue(BaseModel):
    """A cue on screen with its track's settings."""

    text: str
    blur_settings: BlurSettings
    # Where the text was recognised on the frame: x, y, width, height.
    box: tuple[int, int, int, int] | None = None
    # Real times in seconds. With them the preview builds the same text mask as the render,
    # without them hybrid builds it from the previewed frame alone.
    start: float | None = None
    end: float | None = None
    # [start, end] of the same track's other cues close to this one, where no clean frame can be taken.
    nearby: list[tuple[float, float]] = Field(default_factory=list, max_length=32)


class LibraryFile(BaseModel):
    # Relative to the library folder, with forward slashes.
    path: str
    size: int
    modified: float
