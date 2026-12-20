"""Tests for the selection bar, the status bar's pills, the layout of the
views, dragging the tabs, and the tools that sit on the views."""

import re

import numpy as np

from conftest import TWELVE, make_stripes
from test_ui_round3 import NONE, SHIFT, open_image, win  # noqa: F401
from test_ui_round3b import half_clear


def bar_text(win) -> str:
    return win.viewport.selection_bar.text.text()


# ------------------------------------------------- selection and status bar ------

def test_selection_bar_counts_pixels(win):
    p = win.project                                       # 12 stripes of 60 pixels
    info = p.groups()[0]
    win._on_channel_clicked(info.index, NONE)
    n = info.pixel_count
    assert bar_text(win) == f"1 channel, {n} pixels ({n / 720:.2%})"
    other = next(i.member_idx[0] for i in p.groups() if i.index != info.index)
    win._on_colors_clicked(np.array([other]), SHIFT)
    assert bar_text(win) == f"1 channel + 1 color, {n + 60} pixels ({(n + 60) / 720:.2%})"


def test_selection_bar_one_pixel_and_cutoff(open_image):
    image = make_stripes(TWELVE)
    image.putpixel((0, 0), (90, 20, 120, 255))
    win = open_image(image)
    win._on_colors_clicked(np.array([win.project.color_at_pixel(0, 0)]), NONE)
    assert bar_text(win) == "1 color, 1 pixel (0.14%)"
    win = open_image(half_clear(50))
    win._change_alpha(alpha_threshold=60)                 # 60 of the 720 don't count now
    win._on_colors_clicked(np.array([win.project.color_at_pixel(7, 0)]), NONE)
    assert bar_text(win) == "1 color, 60 pixels (9.09%)"


def test_status_pills(win):
    bar, p = win.status, win.project
    f = p.fidelity_report()
    texts = [pill.text() for pill in bar.pills if not pill.isHidden()]
    assert texts[1:] == ["72\u00d710 (720 pixels)", "12 colors", "8 channels",
                         f"Detail kept {f['edges_kept']:.1%}", f"Contrast {f['contrast_kept']:.1%}",
                         f"Color error {f['mean_delta_e']:.2f}", f"95% under {f['p95_delta_e']:.2f}"]
    assert all(len(pill.toolTip()) > 15 for pill in bar.pills)
    win.set_status("Saved")
    assert bar.text() == "Saved" and not bar.has_pills()
    win._on_colors_clicked(np.array([0]), NONE)           # one color: about that color
    shown = [pill for pill in bar.pills if not pill.isHidden()]
    assert len(shown) == 3 and "60 pixels (8.33%)" in bar.text() and "channel" in bar.text()
    assert all(pill.toolTip() for pill in shown)
    win.clear_selection()
    assert "(720 pixels)" in bar.text() and "Detail kept" in bar.text()


def test_status_pills_while_measuring_and_with_a_cutoff(open_image):
    win = open_image(half_clear(50))
    assert "count" not in win.status.pills[1].toolTip()
    win._change_alpha(alpha_threshold=60)
    assert "660 of them count" in win.status.pills[1].toolTip()
    win.fidelity = {}
    win.show_status()
    assert len(re.findall(r"\.\.\.", win.status.text())) == 4


def test_status_pills_wrap_inside_the_bar(win, qtbot):
    win.prefs.ui_percent = 150
    win.apply_preferences()
    win.show_status()
    win.resize(win.minimumWidth(), 860)
    qtbot.wait(50)
    bar = win.status
    tops = set()
    for pill in bar.pills:
        spot = pill.geometry().translated(bar.pill_host.pos())
        assert bar.rect().contains(spot)
        tops.add(spot.y())
    assert len(tops) > 1
