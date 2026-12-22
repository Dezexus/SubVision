from subvision.processing.ocr_engine import PaddleWrapper


def test_parse_results_empty():
    text, conf = PaddleWrapper.parse_results(None, 0.5)
    assert text == ""
    assert conf == 0.0


def _result(*lines):
    return [{"rec_texts": [text for text, _ in lines], "rec_scores": [score for _, score in lines]}]


def test_parse_results_joins_lines_in_order():
    text, conf = PaddleWrapper.parse_results(_result(("First line", 0.95), ("right side", 0.9), (" Second ", 0.99)), 0.5)
    assert text == "First line right side Second"
    assert conf == 0.9


def test_parse_results_filters_low_confidence_and_blank_lines():
    assert PaddleWrapper.parse_results(_result(("Low", 0.1), (" ", 0.9), ("Kept", 0.8)), 0.5) == ("Kept", 0.8)
    assert PaddleWrapper.parse_results(_result(("Low", 0.1)), 0.5) == ("", 0.0)
    assert PaddleWrapper.parse_results(_result(), 0.5) == ("", 0.0)
