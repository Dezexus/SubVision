"""The place of the text on the frame survives recognition."""

from subvision.processing.aggregator import SubtitleAggregator
from subvision.processing.ocr_engine import text_lines


def _result(*lines):
    return [{"rec_texts": [t for t, _, _ in lines], "rec_scores": [s for _, s, _ in lines], "rec_boxes": [b for _, _, b in lines]}]


def test_lines_below_the_threshold_do_not_count():
    result = _result(("Hello", 0.9, [10, 20, 110, 50]), ("noise", 0.3, [0, 0, 500, 500]))
    assert text_lines(result, 0.8) == [("Hello", (10, 20, 100, 30))]
    assert text_lines(None, 0.8) == text_lines([], 0.8) == []


def test_cue_gets_the_median_box_of_its_final_text():
    aggregator = SubtitleAggregator(min_conf=0.8, fps=25.0, step=5)
    boxes = [(100, 50, 200, 40), (102, 50, 198, 40), (100, 50, 900, 40)]
    for i, box in enumerate(boxes):
        aggregator.add_result("Hello there", 0.95, i * 0.2, box)
    aggregator.add_result("Hello the", 0.95, 0.6, (100, 50, 20, 40))
    (cue,) = aggregator.finalize()
    assert cue["box"] == [100, 50, 200, 40]


def test_merged_cues_cover_both_places_and_unknown_place_is_left_out():
    aggregator = SubtitleAggregator(min_conf=0.8, gap_tolerance=0, fps=25.0, step=5)
    aggregator.add_result("Hello there", 0.95, 0.0, (100, 50, 200, 40))
    aggregator.add_result("", 0.0, 0.2)
    aggregator.add_result("Hello there", 0.95, 0.4, (90, 60, 200, 40))
    (cue,) = aggregator.finalize()
    assert cue["box"] == [90, 50, 210, 50]

    plain = SubtitleAggregator(min_conf=0.8, fps=25.0, step=5)
    plain.add_result("Hello there", 0.95, 0.0)
    assert "box" not in plain.finalize()[0]
