from typing import Literal

from pydantic import BaseModel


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


class LibraryFile(BaseModel):
    # Relative to the library folder, with forward slashes.
    path: str
    size: int
    modified: float
