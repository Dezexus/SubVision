"""Tests for render effect configuration."""

import pytest

from subvision.domain.models import BlurSettings
from subvision.rendering.effects.blur import BlurEffect
from subvision.rendering.effects.factory import build_effect
from subvision.rendering.effects.inpainting import InpaintEffect


@pytest.mark.parametrize("mode, effect", [("hybrid", InpaintEffect), ("blur", BlurEffect)])
def test_each_mode_has_one_effect(mode, effect):
    assert type(build_effect(BlurSettings(mode=mode))) is effect
