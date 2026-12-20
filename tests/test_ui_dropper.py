"""Tests for the color dropper in the color picker."""

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from colormask_mapper.ui.color_tools import ColorPicker
from conftest import TWELVE, make_stripes
from test_ui_round3 import NONE, open_image, wait_idle, win  # noqa: F401

LEFT, MIDDLE = Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton
OK, CANCEL = ColorPicker.DialogCode.Accepted, ColorPicker.DialogCode.Rejected


def with_picker(monkeypatch, w, use, g=0):
    """Open channel ``g``'s picker and run ``use(picker)`` while it's open."""
    errors = []

    def run(picker):
        picker.show()
        QApplication.processEvents()
        try:
            result = use(picker)
        except BaseException as exc:             # (Qt would only print it)
            errors.append(exc)
            result = CANCEL
        picker.done(result)
        return result
    monkeypatch.setattr(ColorPicker, "exec", run)
    w.edit_channel_color(g)
    if errors:
        raise errors[0]


def spot(w, x, y) -> QPoint:
    """Where the middle of image pixel (x, y) is in the Original view."""
    return w.viewport.panes["Original"].view.mapFromScene(QPointF(x + .5, y + .5))


def hover(widget, pos: QPoint) -> None:
    # (Without a real screen, QTest.mouseMove only arrives while a button is down.)
    none = Qt.MouseButton.NoButton
    QApplication.sendEvent(widget, QMouseEvent(
        QEvent.Type.MouseMove, QPointF(pos), QPointF(widget.mapToGlobal(pos)), none, none, NONE))


def wheel(widget, pos: QPoint, notches: int) -> None:
    at = QPointF(pos)
    QApplication.sendEvent(widget, QWheelEvent(
        at, QPointF(widget.mapToGlobal(pos)), QPoint(), QPoint(0, 120 * notches),
        Qt.MouseButton.NoButton, NONE, Qt.ScrollPhase.NoScrollPhase, False))


@pytest.mark.parametrize("result", [OK, CANCEL])
def test_pick_a_color_for_a_channel(win, qtbot, monkeypatch, result):
    p = win.project
    x, y = p.width - 2, p.height // 2
    want = tuple(int(c) for c in p.rgba[y, x, :3])
    assert p.output_rgb(0) != want

    def use(picker):
        picker.opacity.slider.setValue(40)
        picker.dropper_button.click()
        drop = picker.dropper
        assert drop.isVisible()
        hover(drop, spot(win, x, y))
        assert drop._color == want and picker.color() != want        # hovering only shows it
        QTest.mouseClick(drop, LEFT, NONE, spot(win, x, y))
        assert picker.color() == want and picker.alpha() == 102
        assert win.preview_colors[0] == (*want, 102) and p.output_colors[0] is None
        assert drop.isVisible()                                      # ready for another try
        return result
    with_picker(monkeypatch, win, use)
    wait_idle(qtbot, win)
    assert (p.output_rgb(0) == want) == (result == OK)
    assert len(win.undo_stack) == (1 if result == OK else 0) and not win.preview_colors


def test_takes_the_original_color_of_dimmed_pixels(win, monkeypatch):
    """Selecting a channel dims the others, and that isn't the texture's color."""
    p = win.project
    win._on_channel_clicked(0, NONE)
    x = int(np.flatnonzero(p.labels[p.inverse[:p.width]] != 0)[0])

    def use(picker):
        picker.dropper_button.click()
        QTest.mouseClick(picker.dropper, LEFT, NONE, spot(win, x, 0))
        assert picker.color() == tuple(p.rgba[0, x, :3])
        return CANCEL
    with_picker(monkeypatch, win, use)


def test_nothing_to_pick(open_image, monkeypatch):
    a = np.full((40, 40, 4), (200, 100, 50, 255), np.uint8)
    a[:, :20] = (0, 0, 0, 0)
    a[:20, 20:] = (20, 90, 160, 255)
    w = open_image(Image.fromarray(a))

    def use(picker):
        before = picker.color()
        picker.dropper_button.click()
        for x, y in ((5, 5), (-2, 5)):                               # transparent; beside the image
            QTest.mouseClick(picker.dropper, LEFT, NONE, spot(w, x, y))
            assert picker.color() == before and picker.dropper._card() is None
        return CANCEL
    with_picker(monkeypatch, w, use)
    w._change_alpha(mode="ignore")                                   # now it's simply black
    assert w.project.alpha_at_pixel(5, 5) == 255


def test_turns_on_the_original_view(win, monkeypatch):
    win.tab_buttons["Reconstruction"].setChecked(True)
    win.tab_buttons["Original"].setChecked(False)

    def use(picker):
        picker.dropper_button.click()
        QApplication.processEvents()
        view = win.viewport.panes["Original"].view.viewport()
        assert win.tab_buttons["Original"].isChecked() and view.isVisible()
        assert picker.dropper.pos() == view.mapToGlobal(QPoint(0, 0))
        assert picker.dropper.size() == view.size()
        return CANCEL
    with_picker(monkeypatch, win, use)


def test_esc_puts_the_dropper_away_first(win, monkeypatch):
    def use(picker):
        picker.dropper_button.click()
        QTest.keyClick(picker, Qt.Key.Key_Escape)
        assert picker.isVisible() and not picker.dropper.isVisible()
        assert not picker.dropper_button.isChecked()
        QTest.keyClick(picker, Qt.Key.Key_Escape)
        assert not picker.isVisible()
        return CANCEL
    with_picker(monkeypatch, win, use)


def test_the_picker_stays_clickable(win, monkeypatch):
    """The dropper lies above the picker, so it needs a hole where that is."""
    def use(picker):
        picker.dropper_button.click()
        drop = picker.dropper
        picker.move(drop.pos() + QPoint(50, 60))
        QApplication.processEvents()
        assert not drop.mask().contains(QPoint(60, 70))
        assert drop.mask().contains(QPoint(10, 10))
        return CANCEL
    with_picker(monkeypatch, win, use)


def test_the_picker_moves_aside(win, monkeypatch):
    def use(picker):
        area = picker.dropper.view_area()

        def covered():
            r = picker.frameGeometry().intersected(area)
            return r.width() * r.height() if r.isValid() else 0
        picker.move(area.center() - picker.rect().center())
        before = covered()
        picker.dropper_button.click()
        assert covered() < before / 2
        place = picker.pos()
        picker.dropper_button.click()
        picker.dropper_button.click()
        assert picker.pos() == place
        return CANCEL
    with_picker(monkeypatch, win, use)


def test_zoom_and_pan(open_image, monkeypatch):
    win = open_image(make_stripes(TWELVE, height=72))
    win.tab_buttons["Color Map"].setChecked(True)
    view, other = (win.viewport.panes[n].view for n in ("Original", "Color Map"))

    def use(picker):
        picker.dropper_button.click()
        drop, pos = picker.dropper, spot(win, 20, 50)
        before, zoom = view._scene_point(QPointF(pos)), view.zoom()
        for _ in range(5):
            wheel(drop, pos, 1)
        after = view._scene_point(QPointF(pos))
        assert view.zoom() == pytest.approx(zoom * 1.25 ** 5) == other.zoom()
        # The same spot is still under the mouse (each step may round by half a screen pixel).
        assert (after - before).manhattanLength() * view.zoom() <= 6
        color = picker.color()
        center = view.center_point()
        QTest.mousePress(drop, MIDDLE, NONE, pos)
        QTest.mouseMove(drop, pos + QPoint(40, 0))
        QTest.mouseRelease(drop, MIDDLE, NONE, pos + QPoint(40, 0))
        moved = (center - view.center_point()).x() * view.zoom()
        assert moved == pytest.approx(40, abs=2) and drop._pan_from is None
        assert picker.color() == color                               # dragging picks nothing
        return CANCEL
    with_picker(monkeypatch, win, use)


def test_tint_picker_has_no_dropper(qtbot):
    d = ColorPicker("Tint", (200, 100, 50))
    qtbot.addWidget(d)
    assert d.dropper_button.isHidden() and d.dropper is None
