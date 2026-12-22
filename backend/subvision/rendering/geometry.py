import math
import re
from typing import Any, Dict, Optional, Tuple


def estimate_text_width(text: str, font_size: int, width_multiplier: float) -> int:
    """Calculate the approximate width of a text string in pixels."""
    if not text:
        return 0

    width = 0.0
    for char in text:
        if re.match(r"[\u4e00-\u9fa5\u3040-\u30ff\uac00-\ud7af\uff00-\uffef]", char):
            width += 1.1
        elif re.match(r"[mwWM@OQG]", char):
            width += 0.95
        elif re.match(r"[A-Z]", char):
            width += 0.8
        elif re.match(r"[0-9]", char):
            width += 0.65
        elif re.match(r"[il1.,!I|:;tfj]", char):
            width += 0.35
        else:
            width += 0.65

    return int(math.ceil(width * font_size * width_multiplier))


def _fitted_roi(box: Any, width: int, height: int, settings: Dict[str, Any]) -> Optional[Tuple[int, int, int, int]]:
    """Zone around the place where the text was recognised, or None if it is unknown."""
    if not settings.get("fit_text", True) or not isinstance(box, (list, tuple)) or len(box) != 4:
        return None
    x, y, w, h = (int(v) for v in box)
    if w <= 0 or h <= 0:
        return None
    pad = max(0, int(settings.get("fit_padding", 8)))
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(width, x + w + pad), min(height, y + h + pad)
    return (x0, y0, x1 - x0, y1 - y0) if x1 > x0 and y1 > y0 else None


def calculate_text_roi(text: str, width: int, height: int, settings: Dict[str, Any], box: Any = None) -> Tuple[int, int, int, int]:
    """Text base rectangle (green area): around ``box``, where the text was recognised, or estimated from the text."""
    if not text:
        return 0, 0, 0, 0
    fitted = _fitted_roi(box, width, height, settings)
    if fitted:
        return fitted

    y_pos = int(settings.get("y", height - 50))
    if y_pos > height:
        y_pos = height - 50

    font_size_px = int(settings.get("font_size", 21))
    width_multiplier = float(settings.get("width_multiplier", 1.0))
    height_multiplier = float(settings.get("height_multiplier", 1.5))

    lines = text.split("\n")
    max_line_width = 0
    for line in lines:
        line_width = estimate_text_width(line, font_size_px, width_multiplier)
        if line_width > max_line_width:
            max_line_width = line_width
    num_lines = len(lines)

    text_h = int((font_size_px + 4) * num_lines * height_multiplier)
    text_w = max_line_width

    # The anchor is the zone's center, left or right edge per `align`, so the
    # edge that matches the text alignment stays put as the cue length changes.
    x_offset = int(settings.get("x_offset", 0) or 0)
    align = settings.get("align", "center")
    if align == "left":
        x = width // 2 + x_offset
    elif align == "right":
        x = width // 2 + x_offset - text_w
    else:
        x = (width - text_w) // 2 + x_offset
    # Keep a shifted zone inside the frame (a centered one is unaffected).
    x = min(x, max(0, width - text_w))
    y = y_pos - text_h

    final_x = max(0, x)
    final_y = max(0, y)
    final_w = min(width - final_x, text_w)
    final_h = min(height - final_y, text_h)

    return final_x, final_y, final_w, final_h


def effect_reach(settings: Dict[str, Any]) -> Tuple[int, int]:
    """How far (x, y) an effect spreads beyond the text ROI. The frontend mirrors this to outline it."""
    if settings.get("mode", "hybrid") == "blur":
        feather = max(0, int(settings.get("feather", 30)))
        return feather, feather
    return hybrid_reach(int(settings.get("font_size", 21)))


def hybrid_reach(font_size_px: int) -> Tuple[int, int]:
    """Margin where hybrid samples the background and dissolves its seam."""
    return max(12, int(font_size_px * 0.5)), max(20, int(font_size_px * 1.4))


def expand_roi(
    roi: Tuple[int, int, int, int],
    pad_x: int,
    pad_y: int,
    frame_w: int,
    frame_h: int,
) -> Tuple[Tuple[int, int, int, int], Tuple[int, int]]:
    """ROI grown by the pads within the frame, and the offset of the original ROI inside it."""
    bx, by, bw, bh = roi
    x0 = max(0, bx - pad_x)
    y0 = max(0, by - pad_y)
    x1 = min(frame_w, bx + bw + pad_x)
    y1 = min(frame_h, by + bh + pad_y)
    return (x0, y0, x1 - x0, y1 - y0), (bx - x0, by - y0)
