"""Tests for rounded tooltips, the letters on the badges, the channel count in
the sidebar, and the channel badges in menus and the color picker."""

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QLabel, QToolTip

from colormask_mapper import palette
from colormask_mapper.ui import theme
from colormask_mapper.ui import widgets as W
from colormask_mapper.ui.channel_panel import all_badge_icon
from colormask_mapper.ui.color_tools import ColorPicker
from test_ui_round3 import NONE, open_image, pixels, wait_idle, win  # noqa: F401

LONG = "A long explanation that\nhas its own line breaks,\nthree lines of them."


def tip_window(qtbot) -> QLabel:
    def find():
        return [w for w in QApplication.topLevelWidgets()
                if w.metaObject().className() == "QTipLabel" and w.isVisible()]
    qtbot.waitUntil(lambda: bool(find()), timeout=3000)
    return find()[0]  # type: ignore[return-value]


def hide_tip(qtbot) -> None:
    QToolTip.hideText()
    qtbot.waitUntil(lambda: not QToolTip.isVisible(), timeout=3000)
    qtbot.wait(20)


# ------------------------------------------------------------ tooltips ------

@pytest.mark.parametrize("look", ["dark", "light"])
@pytest.mark.parametrize("ui", [60, 100, 200])
def test_tooltips_are_rounded(win, qtbot, look, ui):
    win.prefs.theme, win.prefs.ui_percent = look, ui
    win.apply_preferences()
    for text in ("Undo", LONG):
        QToolTip.showText(QPoint(100, 100), text, win)
        tip = tip_window(qtbot)
        assert tip.text() == text                         # the text isn't touched
        assert tip.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        a = pixels(tip.grab().toImage())[..., 3]
        for corner in (a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]):
            assert corner == 0
        assert a[a.shape[0] // 2, a.shape[1] // 2] == 255 and a[0, a.shape[1] // 2] > 0
        needed = tip.fontMetrics().boundingRect(tip.rect(), 0, text)
        assert tip.contentsRect().height() >= needed.height()
        assert tip.contentsRect().width() >= needed.width()
        hide_tip(qtbot)


def test_one_tooltip_after_another_stays_round(win, qtbot):
    QToolTip.showText(QPoint(100, 100), "Undo", win)
    tip_window(qtbot)
    QToolTip.showText(QPoint(140, 140), LONG, win)        # Qt uses the same window again
    a = pixels(tip_window(qtbot).grab().toImage())[..., 3]
    assert a[0, 0] == a[-1, -1] == 0
    hide_tip(qtbot)


# ------------------------------------------------------------- letters ------

@pytest.mark.parametrize("letter", palette.SLOT_KEYS)
@pytest.mark.parametrize("ratio", [1, 1.25, 1.5])
@pytest.mark.parametrize("size", [22, 28, 34, 48])
def test_letters_are_between_their_box_and_their_weight(qtbot, letter, ratio, size):
    n = round(size * ratio)
    img = QImage(n, n, QImage.Format.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(n / size, n / size)
    W.paint_letter(p, QRectF(0, 0, size, size), letter, QColor("white"), theme.FONT_LETTER)
    p.end()
    ink = pixels(img)[..., 3].astype(float)
    for axis in (0, 1):
        line = ink.sum(axis=axis)
        at = np.arange(n) + 0.5
        weight = (line * at).sum() / line.sum() - n / 2
        # The edges of the box, counting half-covered pixels for their part.
        peak = ink.max(axis=axis) / 255
        on = np.flatnonzero(peak > 0)
        box = (on[0] + 1 - peak[on[0]] + on[-1] + peak[on[-1]]) / 2 - n / 2
        assert abs(weight + box) < 0.75                   # as far on one side as on the other
        assert abs(weight) < 0.035 * n


# ------------------------------------------------------- channel count ------

def test_channel_count_is_in_the_sidebar(win, qtbot):
    k = win.k_stepper
    assert win.sidebar.isAncestorOf(k) and not win.channels.isAncestorOf(k) and k.isVisible()
    assert win.tabs.on() == ["Original"]                  # no Color Map needed
    place = k.mapTo(win, QPoint(0, 0))
    bar = win.channels.verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(bar.maximum())
    assert k.mapTo(win, QPoint(0, 0)) == place
    k.minus.click()
    wait_idle(qtbot, win)
    assert win.project.num_groups == 7 and len(win.undo_stack) == 1
    win._merge([0, 1])
    assert k.value() == 7 and "6 channels" in win.status.text()


@pytest.mark.parametrize("ui", [60, 100, 150, 200])
def test_channel_count_fits_the_narrowest_sidebar(win, qtbot, ui):
    win.prefs.ui_percent = ui
    win.apply_preferences()
    win.sidebar.resize(win.channels.needed_width(), win.sidebar.height())
    win.side_col.activate()
    k = win.k_stepper
    box = k.rect().translated(k.mapTo(win.sidebar, QPoint(0, 0)))
    assert win.sidebar.rect().contains(box) and box.width() >= k.minimumSizeHint().width()
    assert box.bottom() < win.channels.geometry().top() + 1


# -------------------------------------------------------------- badges ------

def test_all_channels_badge_shows_every_channel_color(win):
    img = all_badge_icon().pixmap(66, 66).toImage()
    n = img.width()
    seen = set()
    for i in range(8):                                    # the middle of each piece, near the edge
        angle = np.deg2rad((i + 0.5) * 45)
        seen.add(img.pixelColor(int(n / 2 + 0.38 * n * np.sin(angle)),
                                int(n / 2 - 0.38 * n * np.cos(angle))).name())
    assert len(seen) == 8


def test_color_picker_shows_the_channels_badge(win, monkeypatch):
    seen = []

    def look(picker):
        seen.extend(w.pixmap().isNull() for w in picker.bar.findChildren(QLabel)
                    if w is not picker.bar.title)
        return ColorPicker.DialogCode.Rejected
    monkeypatch.setattr(ColorPicker, "exec", look)
    win.edit_channel_color(0)
    assert seen == [False]
