import re

_TIME = r"(\d+:\d{1,2}:\d{1,2}(?:[,.]\d*)?)"
# Timecodes may be split by a line break around the arrow. The index line before them is optional.
_TIMING = re.compile(rf"^(?:[ \t]*\d+[ \t]*\n\s*)?[ \t]*{_TIME}\s*-->\s*{_TIME}[^\n]*$", re.MULTILINE)
_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"[^\n]*\S[^\n]*(?:\n[^\n]*\S[^\n]*)*")
_INDEX_LINE = re.compile(r"\s*\d+\s*\n")


def _to_seconds(value: str) -> float:
    """Convert `H:MM:SS,mmm` to seconds; the fraction is optional."""
    h, m, s = value.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _split_text(content: str, start: int, end: int) -> tuple[str, list[int]]:
    """Split the span between two timecodes into cue text and the line numbers of unreadable cues."""
    parts: list[str] = []
    skipped: list[int] = []
    for block in _BLOCK.finditer(content, start, end):
        text = block.group()
        # A cue whose timecode could not be read: it has an arrow, or an index line of its own
        # after a blank line. Anything else after a blank line continues the current cue.
        after_gap = start == 0 or "\n\n" in re.sub(r"[ \t]", "", content[start : block.start()])
        own_index = after_gap and _INDEX_LINE.match(text)
        if "-->" in text or own_index:
            skipped.append(content.count("\n", 0, block.start()) + 1)
        elif not skipped:
            parts.append(text)
    return "\n".join(parts), skipped


def parse_srt(content: str) -> tuple[list[dict], list[int]]:
    """Parse SRT content into subtitle dictionaries and the line numbers of cues that could not be read."""
    content = content.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    matches = list(_TIMING.finditer(content))

    _, skipped = _split_text(content, 0, matches[0].start() if matches else len(content))
    subtitles: list[dict] = []
    offset = 0.0

    for i, match in enumerate(matches):
        next_start = matches[i + 1].start() if i + 1 < len(matches) else len(content)
        text, unreadable = _split_text(content, match.end(), next_start)
        skipped.extend(unreadable)

        start_sec = _to_seconds(match.group(1))
        end_sec = _to_seconds(match.group(2))
        if i == 0 and start_sec >= 3600:
            offset = start_sec // 3600 * 3600.0

        subtitles.append(
            {
                "id": i + 1,
                "start": max(0.0, start_sec - offset),
                "end": max(0.0, end_sec - offset),
                "text": _TAG.sub("", text).strip(),
                "conf": 1.0,
                "isEdited": False,
            }
        )

    return subtitles, skipped
