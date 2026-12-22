from typing import Any
from pydantic import BaseModel, Field
from subvision.domain.models import LibraryFile, PreviewCue


class VideoMetadata(BaseModel):
    filename: str
    original_filename: str = ""
    total_frames: int
    width: int
    height: int
    fps: float
    duration: float
    display_aspect_ratio: float = 1.0
    # Above 8, a render is written as 10-bit HEVC instead of H.264.
    bit_depth: int = 8


class LibraryListing(BaseModel):
    # False when no library folder is configured.
    available: bool
    files: list[LibraryFile]


class LibraryOpenRequest(BaseModel):
    path: str


class ProcessConfig(BaseModel):
    filename: str
    client_id: str
    languages: str = Field(default="en")
    roi: list[int] = Field(default=[0, 0, 0, 0])
    # One ROI per subtitle track; overrides `roi` when given.
    rois: list[list[int]] | None = None
    step: int | None = None
    min_conf: float | None = None
    smart_skip: bool | None = None
    motion_mse_thresh: float | None = None
    gap_tolerance: int | None = None


class FindRegionConfig(BaseModel):
    filename: str
    client_id: str
    languages: str = "en"
    # The track the region is for; sent back with the result.
    track: int = Field(default=0, ge=0)
    # Regions of the other tracks, where text is not looked for.
    exclude: list[tuple[int, int, int, int]] = Field(default_factory=list, max_length=8)


class BlurPreviewConfig(BaseModel):
    filename: str
    frame_index: int
    # Cues on screen, each with its own track settings.
    cues: list[PreviewCue] = Field(default_factory=list)


class WebSocketMessage(BaseModel):
    type: str
    payload: dict[str, Any] | None = None
