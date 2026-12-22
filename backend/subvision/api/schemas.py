from typing import Tuple, List, Dict, Any, Optional
from pydantic import BaseModel, Field
from subvision.domain.models import BlurSettings, LibraryFile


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
    files: List[LibraryFile]


class LibraryOpenRequest(BaseModel):
    path: str


class PreviewConfig(BaseModel):
    filename: str
    frame_index: int
    roi: List[int]


class ProcessConfig(BaseModel):
    filename: str
    client_id: str
    preset: str = Field(default="⚖️ Balance")
    languages: str = Field(default="en")
    roi: List[int] = Field(default=[0, 0, 0, 0])
    # One ROI per subtitle track; overrides `roi` when given.
    rois: Optional[List[List[int]]] = None
    step: Optional[int] = None
    min_conf: Optional[float] = None
    conf_threshold: Optional[float] = None
    smart_skip: Optional[bool] = None
    motion_mse_thresh: Optional[float] = None
    gap_tolerance: Optional[int] = None


class FindRegionConfig(BaseModel):
    filename: str
    client_id: str
    languages: str = "en"
    # The track the region is for; sent back with the result.
    track: int = Field(default=0, ge=0)
    # Regions of the other tracks, where text is not looked for.
    exclude: List[Tuple[int, int, int, int]] = Field(default_factory=list, max_length=8)


class RenderConfig(BaseModel):
    filename: str
    client_id: str
    subtitles: List[dict]
    blur_settings: BlurSettings
    # Per-track settings indexed by subtitle `track`; tracks past the end use blur_settings.
    track_blur_settings: List[BlurSettings] = Field(default_factory=list)
    original_filename: Optional[str] = None


class PreviewCue(BaseModel):
    text: str
    blur_settings: BlurSettings
    # Where the text was recognised on the frame: x, y, width, height.
    box: Optional[Tuple[int, int, int, int]] = None
    # Times in seconds. With them the preview builds the same text mask as the render.
    start: Optional[float] = None
    end: Optional[float] = None
    # [start, end] of the same track's other cues close to this one.
    nearby: List[Tuple[float, float]] = Field(default_factory=list, max_length=32)


class BlurPreviewConfig(BaseModel):
    filename: str
    frame_index: int
    # Cues on screen, each with its own track settings.
    cues: List[PreviewCue] = Field(default_factory=list)


class WebSocketMessage(BaseModel):
    type: str
    payload: Optional[Dict[str, Any]] = None
