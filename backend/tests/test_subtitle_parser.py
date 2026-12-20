import pytest

from subvision.processing.subtitle_parser import parse_srt


def _texts(content: str) -> list[str]:
    return [s["text"] for s in parse_srt(content)[0]]


def test_parse_srt_basic():
    content = """1
00:00:01,000 --> 00:00:03,000
Hello world

2
00:00:04,000 --> 00:00:06,000
Second line
"""
    subs, skipped = parse_srt(content)
    assert len(subs) == 2
    assert skipped == []
    assert subs[0]["text"] == "Hello world"
    assert subs[0]["start"] == pytest.approx(1.0)
    assert subs[1]["end"] == pytest.approx(6.0)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("arrow", [" -->\n", "\n--> ", "-->"])
def test_timecode_split_by_line_break_is_read(arrow, newline):
    content = f"\ufeff1\n00:00:01,000 --> 00:00:02,000\nA\n\n2\n00:00:02,000{arrow}00:00:03,500\nB\n".replace("\n", newline)
    subs, skipped = parse_srt(content)
    assert [s["text"] for s in subs] == ["A", "B"]
    assert (subs[1]["start"], subs[1]["end"]) == (2.0, 3.5)
    assert skipped == []


@pytest.mark.parametrize("bad", ["00:00:02,000 --> oops", "00:00:02,000 00:00:03,000"])
def test_unreadable_cue_is_reported_and_kept_out_of_neighbours(bad):
    content = f"1\n00:00:01,000 --> 00:00:02,000\nA\n\n2\n{bad}\nB\n\n3\n00:00:03,000 --> 00:00:04,000\nC\n"
    subs, skipped = parse_srt(content)
    assert [s["text"] for s in subs] == ["A", "C"]
    assert skipped == [5]


def test_unreadable_first_cue_is_reported():
    subs, skipped = parse_srt("1\nbroken\nA\n\n2\n00:00:03,000 --> 00:00:04,000\nB\n")
    assert [s["text"] for s in subs] == ["B"]
    assert skipped == [1]


def test_empty_cue_does_not_swallow_the_next_one():
    assert _texts("1\n00:00:01,000 --> 00:00:02,000\n\n2\n00:00:02,000 --> 00:00:03,000\nB\n") == ["", "B"]


def test_text_lines_and_numbers_are_kept():
    content = "1\n00:00:01,000 --> 00:00:02,000\n2024\n<i>year</i>\n\nafter a gap\n\n2\n00:00:02,000 --> 00:00:03,000\n42\n"
    subs, skipped = parse_srt(content)
    assert [s["text"] for s in subs] == ["2024\nyear\nafter a gap", "42"]
    assert skipped == []


def test_hour_offset_is_removed():
    subs, _ = parse_srt("1\n01:00:01,500 --> 01:00:02,000\nA\n")
    assert (subs[0]["start"], subs[0]["end"]) == (1.5, 2.0)


def test_file_without_cues():
    assert parse_srt("just text\n") == ([], [])


@pytest.mark.asyncio
async def test_import_endpoint_reports_skipped_lines(client):
    content = "1\n00:00:01,000 --> 00:00:02,000\nПривет\n\n2\nbroken\nB\n"
    response = await client.post("/api/process/import_srt", files={"file": ("a.srt", content.encode("utf-8-sig"))})
    assert response.status_code == 200
    data = response.json()
    assert [s["text"] for s in data["subtitles"]] == ["Привет"]
    assert data["skipped_lines"] == [5]
