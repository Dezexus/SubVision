"""Where the subtitles are, from lines of text read on sampled frames."""

import numpy as np
import pytest

from subvision.processing import region_finder
from subvision.processing.region_finder import Line, find_region

W, H = 1920, 1080
TEXTS = ["Where is it?", "So many people are waiting", "I do not regret it", "The seed of the future shall be sown", "Rescue required", "Yes"]


def _line(sample, text, y=960, height=40, center=960, left=None, every=2.0):
    width = 18 * len(text)
    x = left if left is not None else center - width // 2
    return Line(sample, sample * every, text, (x, y, width, height))


def _subtitles(**place):
    return [_line(2 * i, text, **place) for i, text in enumerate(TEXTS)]


def _contains(region, box):
    return region[0] <= box[0] and region[1] <= box[1] and region[0] + region[2] >= box[0] + box[2] and region[1] + region[3] >= box[1] + box[3]


def test_region_has_room_for_lines_longer_than_the_sampled_ones():
    lines = _subtitles()
    region, longest = find_region(lines, W, H)
    assert all(_contains(region, line.box) for line in lines)
    assert region[2] > 0.9 * W and region[3] < 100
    assert longest.text == TEXTS[3]


def test_watermark_is_neither_taken_for_subtitles_nor_let_into_the_region():
    # Right under the subtitles, and starting left of where the longest line ends.
    below = [_line(i, "Work in progress.", y=998, height=28, left=1150) for i in range(12)]
    region, _ = find_region(_subtitles() + below, W, H)
    assert region[1] + region[3] <= 998
    assert find_region(below, W, H) is None

    beside = [_line(i, "CHANNEL", y=965, height=30, left=1600) for i in range(12)]
    region, _ = find_region(_subtitles() + beside, W, H)
    assert region[0] + region[2] <= 1600
    assert all(_contains(region, line.box) for line in _subtitles())


def test_signs_without_a_fixed_place_and_clocks_are_not_subtitles():
    signs = [_line(i, text, y=100 + 130 * i, center=300 + 250 * i) for i, text in enumerate(TEXTS)]
    clock = [_line(i, f"12:{i:02d}", y=40, height=30, left=50) for i in range(12)]
    assert find_region(signs + clock, W, H) is None
    region, _ = find_region(signs + clock + _subtitles(), W, H)
    assert region[1] > 900


def test_second_line_joins_the_region_and_left_alignment_is_kept():
    upper = [_line(2 * i, "upper " + TEXTS[i], y=912) for i in (1, 3)]
    region, _ = find_region(_subtitles() + upper, W, H)
    assert region[1] <= 912 and region[1] + region[3] >= 1000

    left = _subtitles(left=200)
    region, _ = find_region(left, W, H)
    assert 150 < region[0] <= 200 and region[0] + region[2] > 0.9 * W


def test_two_texts_are_enough_only_for_a_short_video():
    assert find_region(_subtitles()[:2], W, H) is None
    assert find_region(_subtitles()[:2], W, H, min_texts=2) is not None


@pytest.mark.parametrize("width", [1280, 3840])
def test_run_reads_reduced_frames_and_reports_stored_pixels(monkeypatch, width):
    height = width * 9 // 16
    shown = {}

    class Engine:
        def predict_batch(self, images):
            assert all(image.shape[1] <= 1280 for image in images)
            results = []
            for image in images:
                text = TEXTS[int(image[0, 0, 0]) % len(TEXTS)]
                half = 8 * len(text)
                results.append([{"rec_texts": [text], "rec_scores": [0.99], "rec_boxes": np.array([[640 - half, 640, 640 + half, 670]])}])
            return results

    class Quiet:
        def progress(self, *_args):
            shown["progress"] = True

        def is_cancelled_sync(self):
            return False

    monkeypatch.setattr(region_finder, "get_video_metadata", lambda _path: {"width": width, "height": height, "fps": 25.0, "total_frames": 3000})
    monkeypatch.setattr(region_finder, "get_paddle_engine", lambda **_kwargs: Engine())
    monkeypatch.setattr(region_finder, "extract_frame_cv2", lambda _path, index, dar: (np.full((height, width, 3), index // 37 % 251, np.uint8), width))

    found = region_finder.run_region_finder("v.mp4", {}, Quiet(), Quiet())
    x, y, w, h = found["region"]
    scale = width / 1280
    assert y <= 640 * scale and y + h >= 670 * scale and h < 80 * scale
    assert 0 <= found["frame"] < 3000 and shown

    nothing = region_finder.run_region_finder("v.mp4", {"exclude": [[0, y, width, h]]}, Quiet(), Quiet())
    assert nothing == {"region": None, "frame": None}
