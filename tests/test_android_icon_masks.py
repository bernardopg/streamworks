"""Máscaras dos fallbacks mantêm silhuetas distintas, sem suprimir o lint."""

import pytest

from tools.svg_to_android_icon import legacy_mask


@pytest.mark.parametrize("size", [48, 72, 96, 144, 192])
def test_legacy_masks_are_distinct_and_inset(size: int) -> None:
    square = legacy_mask("ic_launcher", size)
    circle = legacy_mask("ic_launcher_round", size)
    assert square.startswith("roundrectangle 1,1 ")
    assert circle.startswith("circle ")
    assert circle.endswith(",1")
    assert square != circle
