import numpy as np
import pytest
import cv2

from subvision.domain.models import BlurSettings, PreviewCue
from subvision.rendering.geometry import (
    calculate_text_roi,
    effect_reach,
)
from subvision.rendering.effects.blur import apply_blur_to_frame
from subvision.rendering.cue_frames import clean_frame_indexes
from subvision.rendering.effects.composition import remove_text
from subvision.rendering.effects.factory import build_effect
from subvision.rendering.effects.text_mask import cue_text_mask, generate_text_mask, tight_box_from_mask


SETTINGS = BlurSettings(y=900, font_size=30, sigma=8, feather=40, width_multiplier=1.0, height_multiplier=1.2)


def _settings(**overrides) -> BlurSettings:
    return SETTINGS.model_copy(update=overrides)


def test_blur_covers_the_whole_zone_and_fades_only_outside_it():
    x, y, w, h = roi = (200, 150, 240, 50)
    frame = np.random.default_rng(0).integers(0, 256, (360, 640, 3), dtype=np.uint8)
    original = frame.copy()
    k = 2 * SETTINGS.sigma + 1
    blurred = original
    for _ in range(3):
        blurred = cv2.boxFilter(blurred, -1, (k, k))

    result = apply_blur_to_frame(frame, roi, SETTINGS)

    # Down to the border rows, where an inward fade used to leave letters sharp.
    assert np.abs(result[y : y + h, x : x + w].astype(int) - blurred[y : y + h, x : x + w]).max() <= 1
    reach, _ = effect_reach(_settings(mode="blur"))
    outside = np.ones(frame.shape[:2], dtype=bool)
    outside[y - reach : y + h + reach, x - reach : x + w + reach] = False
    assert np.array_equal(result[outside], original[outside])


def test_blur_of_a_zone_at_the_frame_edge():
    frame = np.random.default_rng(0).integers(0, 256, (100, 200, 3), dtype=np.uint8)
    original = frame.copy()
    result = apply_blur_to_frame(frame, (0, 60, 200, 40), SETTINGS)
    assert result.shape == original.shape
    assert result[60:].std() < original[60:].std() / 3


def test_generate_text_mask_matches_roi_size():
    height, width = 360, 640
    roi = (200, 300, 150, 40)
    frame = np.random.randint(0, 256, (height, width, 3), dtype=np.uint8)
    mask = generate_text_mask(frame, roi, font_size_px=30)
    _, _, bw, bh = roi
    assert mask.shape == (bh, bw)


def test_tight_box_from_mask_shrinks_roi():
    roi = (100, 200, 200, 80)
    mask = np.zeros((80, 200), dtype=np.uint8)
    mask[20:40, 50:150] = 255
    tight, cropped = tight_box_from_mask(mask, roi, pad=2)
    tx, ty, tw, th = tight
    assert tw < 200
    assert th < 80
    assert cropped.shape == (th, tw)
    assert tx >= 100 and ty >= 200


def test_tight_box_keep_height_only_shrinks_width():
    roi = (100, 200, 200, 80)
    mask = np.zeros((80, 200), dtype=np.uint8)
    mask[20:40, 50:150] = 255
    tight, cropped = tight_box_from_mask(mask, roi, pad=2, keep_height=True)
    _, ty, tw, th = tight
    assert tw < 200
    assert th == 80
    assert ty == 200
    assert cropped.shape == (th, tw)


def test_band_blur_alpha_fades_at_vertical_edges():
    from subvision.rendering.effects.composition import _band_blur_alpha

    h, w, font = 120, 400, 28
    pad_y = max(20, int(font * 1.4))
    alpha = _band_blur_alpha(h, w, font, None, pad_y=pad_y)
    assert alpha.shape == (h, w)
    assert float(alpha.max()) > 0.5
    # Top/bottom rows must dissolve into the frame (no hard rectangle).
    assert float(alpha[0].max()) < 0.12
    assert float(alpha[-1].max()) < 0.12
    assert float(alpha[h // 2, w // 2]) > float(alpha[2, w // 2])


def test_generate_text_mask_covers_white_text_with_dark_outline():
    """White glyphs + dark halo must yield a non-empty mask that covers the outline."""
    height, width = 200, 640
    frame = np.full((height, width, 3), 80, dtype=np.uint8)
    roi = (40, 70, 560, 60)
    bx, by, bw, bh = roi
    # Dark outline rectangle then white fill (simulates outlined hardsub).
    cv2.rectangle(frame, (bx + 40, by + 12), (bx + bw - 40, by + bh - 12), (20, 20, 20), 4)
    cv2.putText(
        frame,
        "Hello World",
        (bx + 60, by + 42),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.1,
        (255, 255, 255),
        2,
        cv2.LINE_AA,
    )
    mask = generate_text_mask(frame, roi, font_size_px=30)
    assert mask.shape == (bh, bw)
    assert cv2.countNonZero(mask) > 200
    # Outline pixels near the dark stroke should be marked after dilate.
    outline_strip = mask[8:16, 80 : bw - 80]
    assert cv2.countNonZero(outline_strip) > 0


def test_hybrid_always_modifies_pixels_inside_roi():
    """Anti no-op: active cue ROI must change even with a weak/empty stroke mask."""
    width, height = 640, 360
    text = "Sample subtitle"
    text_roi = calculate_text_roi(text, width, height, SETTINGS)
    bx, by, bw, bh = text_roi
    assert bw > 0 and bh > 0

    frame = np.random.randint(40, 200, (height, width, 3), dtype=np.uint8)
    # Paint obvious white subtitle into the ROI so inpaint+band blur has work.
    cv2.putText(
        frame,
        "SUBTITLE",
        (bx + 10, by + bh // 2 + 8),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.0,
        (255, 255, 255),
        2,
        cv2.LINE_AA,
    )
    original = frame.copy()
    result = remove_text(frame, text_roi, SETTINGS)
    inside = result[by : by + bh, bx : bx + bw]
    orig_inside = original[by : by + bh, bx : bx + bw]
    assert not np.array_equal(inside, orig_inside)


def test_hybrid_empty_mask_still_applies_band_blur():
    width, height = 640, 360
    roi = (100, 280, 400, 50)
    frame = np.random.randint(0, 256, (height, width, 3), dtype=np.uint8)
    original = frame.copy()
    empty = np.zeros((roi[3], roi[2]), dtype=np.uint8)
    result = remove_text(frame, roi, SETTINGS, empty)
    bx, by, bw, bh = roi
    assert not np.array_equal(result[by : by + bh, bx : bx + bw], original[by : by + bh, bx : bx + bw])
    # Feather may extend outside the geometric ROI; far field must stay intact.
    pad_y = max(20, int(30 * 1.4))
    pad_x = max(12, int(30 * 0.5))
    y0 = max(0, by - pad_y)
    y1 = min(height, by + bh + pad_y)
    x0 = max(0, bx - pad_x)
    x1 = min(width, bx + bw + pad_x)
    outside = np.ones((height, width), dtype=bool)
    outside[y0:y1, x0:x1] = False
    assert np.array_equal(result[outside], original[outside])


def test_hybrid_inpaint_does_not_modify_far_outside_expanded_roi():
    width, height = 640, 360
    text = "Sample subtitle"
    text_roi = calculate_text_roi(text, width, height, SETTINGS)
    bx, by, bw, bh = text_roi
    assert bw > 0 and bh > 0

    frame = np.random.randint(0, 256, (height, width, 3), dtype=np.uint8)
    original = frame.copy()

    result = remove_text(frame, text_roi, SETTINGS)

    font = SETTINGS.font_size
    pad_y = max(20, int(font * 1.4))
    pad_x = max(12, int(font * 0.5))
    y0 = max(0, by - pad_y)
    y1 = min(height, by + bh + pad_y)
    x0 = max(0, bx - pad_x)
    x1 = min(width, bx + bw + pad_x)
    outside_mask = np.ones((height, width), dtype=bool)
    outside_mask[y0:y1, x0:x1] = False
    assert np.array_equal(result[outside_mask], original[outside_mask])


def test_text_roi_shifts_horizontally_and_stays_in_frame():
    width, height = 1920, 1080
    centered = calculate_text_roi("Hello world", width, height, SETTINGS)
    shifted = calculate_text_roi("Hello world", width, height, _settings(x_offset=250))
    assert shifted[0] == centered[0] + 250
    assert shifted[2] == centered[2]

    pushed = calculate_text_roi("Hello world", width, height, _settings(x_offset=-5000))
    assert pushed[0] == 0
    assert pushed[2] == centered[2]


@pytest.mark.parametrize("align, edge", [("left", 0), ("right", 1)])
def test_aligned_zone_keeps_its_edge_as_line_length_changes(align, edge):
    width, height = 1920, 1080
    settings = _settings(align=align, x_offset=-700 if align == "left" else 700)
    short = calculate_text_roi("Hi", width, height, settings)
    long = calculate_text_roi("A much longer subtitle line", width, height, settings)
    edges = [(r[0], r[0] + r[2]) for r in (short, long)]
    assert edges[0][edge] == edges[1][edge] == (260 if align == "left" else 1660)
    assert long[2] > short[2]


ROI = (60, 80, 400, 50)


def _scene(seed: int = 3) -> np.ndarray:
    """A still background with detail inside and around the zone."""
    frame = np.full((220, 520, 3), 90, dtype=np.uint8)
    for x in np.random.default_rng(seed).integers(0, 520, 25):
        cv2.line(frame, (int(x), 0), (int(x), 219), (150, 140, 60), 2)
    return frame


def _with_text(frame: np.ndarray, text: str = "Hello") -> np.ndarray:
    frame = frame.copy()
    cv2.putText(frame, text, (80, 115), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 6, cv2.LINE_AA)
    cv2.putText(frame, text, (80, 115), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
    return frame


def _text_pixels(text: str = "Hello") -> np.ndarray:
    x, y, w, h = ROI
    return cv2.absdiff(_with_text(_scene(), text), _scene()).max(axis=2)[y : y + h, x : x + w] > 40


def test_clean_frame_keeps_background_details_out_of_the_mask():
    frame = _with_text(_scene())
    plain = generate_text_mask(frame, ROI, 30)
    refined = generate_text_mask(frame, ROI, 30, [_scene()])
    assert (refined > 0)[_text_pixels()].all()
    assert (refined > 0).mean() < 0.6 * (plain > 0).mean()


@pytest.mark.parametrize("clean", [_scene(seed=9), _with_text(_scene()), np.zeros((100, 100, 3), np.uint8)], ids=["moved", "same text", "other size"])
def test_unusable_clean_frame_is_ignored(clean):
    frame = _with_text(_scene())
    assert np.array_equal(generate_text_mask(frame, ROI, 30, [clean]), generate_text_mask(frame, ROI, 30))


def test_refined_mask_does_not_narrow_the_zone():
    # "Hello" was on screen before the cue, so the comparison takes it for background.
    frame = _with_text(_scene(), "Hello big world")
    plain = generate_text_mask(frame, ROI, 30)
    refined = generate_text_mask(frame, ROI, 30, [_with_text(_scene())])
    assert not np.array_equal(plain, refined)
    assert cue_text_mask([plain], ROI, 6, [refined])[0] == cue_text_mask([plain], ROI, 6)[0]


def test_clean_frames_avoid_cues_and_the_ends_of_the_video():
    busy = np.zeros(100, dtype=bool)
    busy[30:40] = busy[50:60] = True
    # 0.15 s at 20 fps is 3 frames, the search stops after 20.
    assert clean_frame_indexes(30, 40, 20.0, 100, busy) == [27, 42]
    busy[40:80] = True
    assert clean_frame_indexes(30, 40, 20.0, 100, busy) == [27]
    assert clean_frame_indexes(0, 40, 20.0, 40, busy) == []


@pytest.mark.parametrize("deviation", [0, 4])
def test_hybrid_restores_the_grain_of_the_surroundings(deviation):
    noise = np.random.default_rng(1).normal(0, deviation, (300, 700, 1)) if deviation else 0
    clean = np.clip(np.full((300, 700, 3), 110) + noise, 0, 255).astype(np.uint8)
    roi = (100, 120, 500, 50)
    empty = np.zeros((50, 500), dtype=np.uint8)
    result = remove_text(clean.copy(), roi, SETTINGS, empty)
    again = remove_text(clean.copy(), roi, SETTINGS, empty)
    assert result[135:155, 150:550].std() == pytest.approx(deviation, abs=0.8)
    assert np.array_equal(result, again)


@pytest.mark.parametrize("font_size", [20, 30, 60])
def test_hybrid_leaves_no_trace_of_the_text(font_size):
    height = int(font_size * 1.7)
    roi = (100, 150, 500, height)
    frame = np.full((400, 700, 3), 110, dtype=np.uint8)
    scale, baseline = font_size / 30, 150 + int(font_size * 1.2)
    cv2.putText(frame, "Subtitle", (120, baseline), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 6, cv2.LINE_AA)
    cv2.putText(frame, "Subtitle", (120, baseline), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 2, cv2.LINE_AA)
    result = remove_text(frame, roi, _settings(font_size=font_size))
    assert np.abs(result.astype(int) - 110).max() <= 2


def test_inpaint_effect_compares_a_cue_with_the_frames_around_it(monkeypatch):
    from subvision.core.timeline import Timeline
    from subvision.rendering.effects import inpainting

    read = []

    def extract(_path, index, dar=None):
        read.append(round(index))
        return (_with_text(_scene()) if 20 <= round(index) < 60 else _scene()), 520

    monkeypatch.setattr(inpainting, "extract_frame_cv2", extract)
    monkeypatch.setattr(inpainting, "get_timeline", lambda _path: Timeline(20.0))
    effect = inpainting.InpaintEffect(_settings(y=130, x_offset=-140))
    effect.prepare([{"text": "Hello", "start": 1.0, "end": 3.0}], 520, 220, 20.0, 100, "v.mp4")

    assert min(read) == 16 and max(read) == 63
    ((_, mask, _),) = effect.frame_inpaint_map[40]
    assert 0.15 < (mask > 0).mean() < 0.9
    result = effect.apply(_with_text(_scene()), 40)
    assert np.array_equal(result, effect.apply(_with_text(_scene()), 40))


def test_noise_raises_the_mask_thresholds_so_grain_stays_out():
    noisy = np.clip(np.full((220, 520, 3), 110) + np.random.default_rng(4).normal(0, 6, (220, 520, 1)), 0, 255).astype(np.uint8)
    assert (generate_text_mask(noisy, ROI, 30) > 0).mean() < 0.1
    text = cv2.absdiff(_with_text(noisy), noisy).max(axis=2)[80:130, 60:460] > 40
    assert (generate_text_mask(_with_text(noisy), ROI, 30) > 0)[text].all()


def test_preview_builds_the_mask_of_the_render(monkeypatch):
    from subvision.core.timeline import Timeline
    from subvision.rendering import blur_preview
    from subvision.rendering.effects import inpainting

    def extract(_path, index, dar=None):
        return (_with_text(_scene()) if 20 <= round(index) < 60 else _scene()), 520

    for module in (inpainting, blur_preview):
        monkeypatch.setattr(module, "extract_frame_cv2", extract)
        monkeypatch.setattr(module, "get_timeline", lambda _path: Timeline(20.0))
    monkeypatch.setattr(blur_preview, "get_video_metadata", lambda _path: {"fps": 20.0, "total_frames": 100})
    monkeypatch.setattr(blur_preview.os.path, "getmtime", lambda _path: 1.0)
    blur_preview._cue_region.cache_clear()

    settings = _settings(mode="hybrid", y=130, x_offset=-140)
    effect = inpainting.InpaintEffect(settings)
    effect.prepare([{"text": "Hello", "start": 1.0, "end": 3.0}], 520, 220, 20.0, 100, "v.mp4")
    rendered = effect.apply(_with_text(_scene()), 40)

    cue = PreviewCue(text="Hello", blur_settings=settings, start=1.0, end=3.0)
    assert np.array_equal(blur_preview.generate_blur_preview("v.mp4", 40, [cue]), rendered)
    # A frame alone gives another mask: the background details stay in it.
    alone = blur_preview.generate_blur_preview("v.mp4", 40, [PreviewCue(text="Hello", blur_settings=settings)])
    assert not np.array_equal(alone, rendered)


def _prepared(monkeypatch, frame_at, cue=(1.0, 3.0), **settings):
    """Hybrid effect for the cue "Hello" on a 100-frame, 20 fps video made of ``frame_at(index)``."""
    from subvision.core.timeline import Timeline
    from subvision.rendering.effects import inpainting

    monkeypatch.setattr(inpainting, "extract_frame_cv2", lambda _path, index, dar=None: (frame_at(round(index)), 520))
    monkeypatch.setattr(inpainting, "get_timeline", lambda _path: Timeline(20.0))
    effect = build_effect(_settings(**{"y": 130, "x_offset": -140, **settings}))
    effect.prepare([{"text": "Hello", "start": cue[0], "end": cue[1]}], 520, 220, 20.0, 100, "v.mp4")
    return effect


def _without_references(effect):
    from subvision.rendering.effects.inpainting import InpaintEffect

    plain = InpaintEffect(effect.blur_settings)
    plain.frame_inpaint_map = {index: [region._replace(references=()) for region in regions] for index, regions in effect.frame_inpaint_map.items()}
    return plain


def _error(result: np.ndarray, truth: np.ndarray) -> float:
    return float(np.abs(result[60:150].astype(int) - truth[60:150]).mean())


def test_still_scene_gets_its_background_back_from_a_frame_nearby(monkeypatch):
    effect = _prepared(monkeypatch, lambda i: _with_text(_scene()) if 20 <= i < 60 else _scene())
    ((_, _, references),) = effect.frame_inpaint_map[40]
    assert len(references) == 2

    restored = effect.apply(_with_text(_scene()), 40)
    blurred = _without_references(effect).apply(_with_text(_scene()), 40)
    assert _error(restored, _scene()) < 0.2 * _error(blurred, _scene())
    # The lines of the background run on through the place of the text.
    assert np.abs(restored.astype(int) - _scene()).max() <= 12


def test_brightness_drift_is_carried_over_to_the_restored_background(monkeypatch):
    effect = _prepared(monkeypatch, lambda i: _with_text(_scene()) if 20 <= i < 60 else _scene())
    brighter = cv2.add(_scene(), (6, 6, 6, 0))
    assert _error(effect.apply(_with_text(brighter), 40), brighter) < 0.5


@pytest.mark.parametrize("opacity", [0.15, 0.3, 0.6, 1.0])
def test_frame_that_still_shows_the_text_is_not_used(monkeypatch, opacity):
    faded = cv2.addWeighted(_with_text(_scene()), opacity, _scene(), 1 - opacity, 0)
    effect = _prepared(monkeypatch, lambda i: _with_text(_scene()) if 20 <= i < 60 else faded)
    assert effect.frame_inpaint_map[40][0][2] == ()


def test_frame_of_another_scene_is_not_used(monkeypatch):
    effect = _prepared(monkeypatch, lambda i: _with_text(_scene()) if 20 <= i < 60 else _scene(seed=9))
    assert effect.frame_inpaint_map[40][0][2] == ()


def test_scene_cut_inside_a_cue_uses_the_frame_of_each_side(monkeypatch):
    def frame_at(i):
        scene = _scene() if i < 40 else _scene(seed=9)
        return _with_text(scene) if 20 <= i < 60 else scene

    effect = _prepared(monkeypatch, frame_at)
    for index, seed in ((30, 3), (50, 9)):
        assert _error(effect.apply(_with_text(_scene(seed=seed)), index), _scene(seed=seed)) < 0.5


def test_changed_frame_falls_back_to_the_fill(monkeypatch):
    effect = _prepared(monkeypatch, lambda i: _with_text(_scene()) if 20 <= i < 60 else _scene())
    moved = _with_text(_scene(seed=9))
    assert np.array_equal(effect.apply(moved.copy(), 40), _without_references(effect).apply(moved.copy(), 40))


def test_object_passing_the_zone_is_kept(monkeypatch):
    def with_object(frame):
        cv2.rectangle(frame, (200, 40), (230, 180), (30, 60, 200), -1)
        return frame

    effect = _prepared(monkeypatch, lambda i: _with_text(_scene()) if 20 <= i < 60 else _scene())
    result = effect.apply(_with_text(with_object(_scene())), 40)
    # The old background is not painted over the object, and far from it the scene is restored.
    assert np.abs(result[70:140, 205:225].astype(int) - (30, 60, 200)).mean() < 40
    assert _error(result[:, :120], _scene()[:, :120]) < 0.5


def test_text_missing_from_the_mask_is_still_hidden(monkeypatch):
    # A zone wider than the text the mask was built from, with more text in it on this frame.
    effect = _prepared(monkeypatch, lambda i: _with_text(_scene()) if 20 <= i < 60 else _scene(), x_offset=-90, width_multiplier=4.0)
    ((roi, _, references),) = effect.frame_inpaint_map[40]
    shown = _with_text(_scene(), "Hello big world")
    extra = cv2.absdiff(shown, _with_text(_scene())).max(axis=2) > 40
    assert references and extra[:, roi[0] : roi[0] + roi[2]].sum() == extra.sum() > 500

    result = effect.apply(shown.copy(), 40)
    assert np.abs(result.astype(int) - shown)[extra].mean() > 30


def test_zone_of_a_recognised_cue_surrounds_its_text():
    settings = _settings(fit_padding=10)
    assert calculate_text_roi("Hi", 1920, 1080, settings, [500, 960, 900, 40]) == (490, 950, 920, 60)
    assert calculate_text_roi("Hi", 1920, 1080, settings, [2, 1045, 1915, 30]) == (0, 1035, 1920, 45)


@pytest.mark.parametrize("box, extra", [(None, {}), ([1, 2], {}), ([5, 5, 0, 9], {}), ([500, 960, 900, 40], {"fit_text": False})])
def test_zone_is_estimated_without_a_usable_place(box, extra):
    settings = _settings(**extra)
    assert calculate_text_roi("Hi", 1920, 1080, settings, box) == calculate_text_roi("Hi", 1920, 1080, SETTINGS)


def test_both_effects_use_the_place_of_the_cue(monkeypatch):
    from subvision.rendering.effects.blur import BlurEffect

    cue = {"text": "Hello", "start": 1.0, "end": 3.0, "box": [70, 85, 100, 40]}
    blur = BlurEffect(_settings(fit_padding=5))
    blur.prepare([cue], 520, 220, 20.0, 100, "")
    assert blur.frame_blur_map[40] == [(65, 80, 110, 50)]


@pytest.mark.parametrize("mode", ["hybrid", "blur"])
def test_cue_at_the_end_covers_frames_the_container_did_not_count(monkeypatch, mode):
    effect = _prepared(monkeypatch, lambda _i: _with_text(_scene()), cue=(4.0, 9.0), mode=mode)
    frame = _with_text(_scene())
    assert not np.array_equal(effect.apply(frame.copy(), 102), frame)
    assert np.array_equal(effect.apply(frame.copy(), 70), frame)
