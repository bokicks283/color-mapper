"""Shared test fixtures.

A *fixture* is a function pytest runs to build something a test needs. A test
asks for it simply by naming it as a parameter, e.g. ``def test_x(twelve_color_image)``.
All test images are generated in code, so the repo never contains real game art.
"""

import os

# Qt widget tests draw "offscreen": no windows pop up, and they also run on
# machines without a screen (CI). Must be set before Qt starts.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402  (imports after the line above, on purpose)
import pytest
from PIL import Image

# 12 clearly different colors (sRGB). More than 8, so the tool must merge.
TWELVE = [
    (200, 30, 30), (210, 40, 35),     # two reds (should end up together)
    (30, 160, 40), (40, 170, 50),     # two greens
    (30, 40, 200),                    # blue
    (240, 240, 235), (250, 250, 250), # two whites
    (15, 15, 15),                     # near-black
    (230, 200, 30),                   # yellow
    (40, 200, 210),                   # cyan
    (200, 40, 190),                   # magenta
    (128, 90, 60),                    # brown
]


def make_stripes(colors, stripe=6, height=10, alpha=None) -> Image.Image:
    """Vertical stripes, one per color, each ``stripe`` pixels wide."""
    arr = np.zeros((height, stripe * len(colors), 4), dtype=np.uint8)
    for i, c in enumerate(colors):
        arr[:, i * stripe:(i + 1) * stripe, :3] = c
    arr[..., 3] = 255 if alpha is None else alpha
    return Image.fromarray(arr, "RGBA")


@pytest.fixture
def twelve_color_image():
    return make_stripes(TWELVE)


@pytest.fixture(autouse=True)
def dont_ask_to_save(monkeypatch):
    """Windows with unsaved edits ask before they close. Nobody is there to
    answer during a test, so answer "Don't save" for them."""
    monkeypatch.setattr("color_mapper.ui.main_window.choose", lambda *_args: "Don't save")


@pytest.fixture(autouse=True)
def private_app_data(monkeypatch, tmp_path_factory):
    """The error log goes to %LOCALAPPDATA%: during tests, to a folder of
    their own instead of the real one."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path_factory.mktemp("appdata")))


@pytest.fixture(scope="session")
def qapp():
    """Replace pytest-qt's plain QApplication with ours, so every UI test runs
    with the bundled fonts and style and measures text like the real app."""
    from color_mapper.ui.app import make_app
    return make_app()
