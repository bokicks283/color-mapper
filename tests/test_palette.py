"""Tests for palette.py: slot definitions and color-space math.

pytest finds any function whose name starts with ``test_`` in files named
``test_*.py`` and runs it. A plain ``assert`` that fails = a failing test.
"""

import numpy as np
import pytest

from colormask_mapper import palette


def test_eight_unique_corner_slots():
    # Every slot must be a corner of the RGB cube (each channel 0 or 255)...
    assert len(palette.SLOT_KEYS) == 8
    for rgb in palette.SLOT_RGB.values():
        assert all(c in (0, 255) for c in rgb)
    # ...and no two slots may share a color.
    assert len(set(palette.SLOT_RGB.values())) == 8


def test_param_names():
    assert palette.SLOT_PARAM["R"] == "RedColor"
    assert palette.SLOT_PARAM["K"] == "BlackColor"


def test_srgb_linear_roundtrip():
    # Converting every possible 0-255 value to linear and back must be lossless.
    values = np.arange(256, dtype=np.uint8)
    rgb = np.stack([values, values, values], axis=-1)
    assert np.array_equal(palette.linear_to_srgb(palette.srgb_to_linear(rgb)), rgb)


def test_known_linear_values():
    lin = palette.srgb_to_linear(np.array([0, 128, 255]))
    assert lin[0] == 0.0
    assert lin[2] == pytest.approx(1.0)
    # sRGB 128 is only ~21.6% of the light of 255: the gamma curve at work.
    assert lin[1] == pytest.approx(0.2158605, abs=1e-6)


def test_lab_reference_points():
    lab = palette.srgb_to_lab(np.array([[255, 255, 255], [0, 0, 0], [255, 0, 0]]))
    assert lab[0] == pytest.approx([100, 0, 0], abs=0.05)   # white
    assert lab[1] == pytest.approx([0, 0, 0], abs=0.05)     # black
    # Reference Lab for pure sRGB red (D65).
    assert lab[2] == pytest.approx([53.24, 80.09, 67.20], abs=0.05)


def test_hex_roundtrip():
    assert palette.rgb_to_hex((255, 136, 0)) == "FF8800"
    assert palette.hex_to_rgb("#ff8800") == (255, 136, 0)
    with pytest.raises(ValueError):
        palette.hex_to_rgb("FFF")
