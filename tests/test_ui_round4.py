"""Tests for the selection bar, the status bar's pills, the layout of the
views, dragging the tabs, and the tools that sit on the views."""

import re

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QEnterEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from conftest import TWELVE, make_stripes
from colormask_mapper.ui.main_window import change_text
from test_ui_round3 import NONE, SHIFT, open_image, wait_idle, win  # noqa: F401
from test_ui_round3b import half_clear, mouse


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


@pytest.mark.parametrize("kept, text", [(0.839, "\u221216.1%"), (1.12, "+12.0%"), (1.0, "0.0%"),
                                        (0.9999, "0.0%")])
def test_contrast_is_shown_as_a_change(win, kept, text):
    win.fidelity = {**win.fidelity, "contrast_kept": kept}
    win.show_status()
    assert f"Contrast {text}" in [pill.text() for pill in win.status.pills]


def test_status_pills(win):
    bar, p = win.status, win.project
    f = p.fidelity_report()
    texts = [pill.text() for pill in bar.pills if not pill.isHidden()]
    assert texts[1:] == ["72\u00d710, 720 pixels, 12 colors, 8 channels",
                         f"Detail kept {f['edges_kept']:.1%}",
                         f"Contrast {change_text(f['contrast_kept'] - 1)}",
                         f"Color error \u0394E {f['mean_delta_e']:.2f}, worst 5%: {f['p95_delta_e']:.2f}+"]
    assert [bool(pill.toolTip()) for pill in bar.pills] == [True, False] + [True] * 3
    win.set_status("Saved")
    assert bar.text() == "Saved" and not bar.has_pills()
    win._on_colors_clicked(np.array([0]), NONE)           # one color: about that color
    shown = [pill for pill in bar.pills if not pill.isHidden()]
    assert len(shown) == 3 and "60 pixels (8.33%)" in bar.text() and "channel" in bar.text()
    assert all(pill.toolTip() for pill in shown)
    win.clear_selection()
    assert "720 pixels," in bar.text() and "Detail kept" in bar.text()


def test_status_pills_while_measuring(win):
    win.fidelity = {}
    win.show_status()
    assert len(re.findall(r"\.\.\.", win.status.text())) == 3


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


# --------------------------------------------------- layout of the views ------

def turn_on(win, qtbot, *names):
    for name in names:                                    # (the last one can't be turned off)
        win.tab_buttons[name].setChecked(True)
    for name, b in win.tab_buttons.items():
        b.setChecked(name in names)
    wait_idle(qtbot, win)
    qtbot.wait(20)


def spots(win) -> list[tuple[float, ...]]:
    """Left, top, width and height of each view, in halves of the area."""
    area = win.viewport.rect()
    out = []
    for name in win.viewport.visible_names():
        g = win.viewport.panes[name].geometry()
        out.append(tuple(round(v * 2) / 2 for v in (
            g.x() / area.width(), g.y() / area.height(),
            g.width() / area.width(), g.height() / area.height())))
    return out


def test_layouts(win, qtbot):
    split = win.toolbar.split_button
    turn_on(win, qtbot, "Color Map")
    assert spots(win) == [(0, 0, 1, 1)] and not split.isEnabled()
    assert "exactly two" in split.toolTip()
    turn_on(win, qtbot, "Original", "Alpha")
    assert spots(win) == [(0, 0, .5, 1), (.5, 0, .5, 1)] and split.isEnabled()
    split.click()
    qtbot.wait(20)
    assert spots(win) == [(0, 0, 1, .5), (0, .5, 1, .5)]
    assert split.icon_name == "rows" and win.prefs.stacked_views
    turn_on(win, qtbot, "Original", "Reconstruction", "Alpha")
    assert spots(win) == [(0, 0, 1, .5), (0, .5, .5, .5), (.5, .5, .5, .5)]
    assert not split.isEnabled()
    turn_on(win, qtbot, *win.tab_buttons)
    assert spots(win) == [(0, 0, .5, .5), (.5, 0, .5, .5), (0, .5, .5, .5), (.5, .5, .5, .5)]


def all_visible(win) -> bool:
    for name in win.viewport.visible_names():
        view = win.viewport.panes[name].view
        seen = view.mapToScene(view.viewport().rect()).boundingRect()
        if not seen.contains(QRectF(view.item.pixmap().rect())):
            return False
    return True


@pytest.mark.parametrize("size", [(600, 60), (60, 600), (300, 300)])
def test_fit_shows_the_whole_image_in_every_view(open_image, qtbot, size):
    win = open_image(Image.new("RGBA", size, (200, 30, 30, 255)))
    for count in (1, 2, 3, 4, 2):
        turn_on(win, qtbot, *list(win.tab_buttons)[:count])      # stays fitted by itself
        assert all_visible(win)
        zooms = {win.viewport.panes[n].view.zoom() for n in win.viewport.visible_names()}
        assert len(zooms) == 1
    win._toggle_split()
    qtbot.wait(20)
    assert all_visible(win)
    win.resize(1100, 700)
    qtbot.wait(20)
    assert all_visible(win)


def test_own_zoom_survives_a_new_layout(win, qtbot):
    view = win.viewport.panes["Original"].view
    view.set_zoom(40)
    view.centerOn(20, 5)
    view.viewChanged.emit()
    center = view.center_point()
    turn_on(win, qtbot, "Original", "Color Map", "Reconstruction")
    for name in win.viewport.visible_names():
        v = win.viewport.panes[name].view
        assert v.zoom() == 40 and (v.center_point() - center).manhattanLength() < 0.2
    win.fit_views()
    assert all_visible(win)


# --------------------------------------------------------- moving the tabs ------

def drag_tab(win, name: str, to_x: int, release=True) -> None:
    """Drag a tab to ``to_x`` (measured in the tab bar)."""
    T = QMouseEvent.Type
    tab = win.tab_buttons[name]
    start = tab.mapToGlobal(tab.rect().center())
    goal = QPoint(win.tabs.mapToGlobal(QPoint(to_x, 0)).x(), start.y())
    mouse(tab, T.MouseButtonPress, start)
    for i in range(1, 6):
        mouse(tab, T.MouseMove, start + (goal - start) * i / 5)
    if release:
        mouse(tab, T.MouseButtonRelease, goal)


def test_dragging_tabs_moves_the_views(win, qtbot):
    turn_on(win, qtbot, "Original", "Color Map", "Reconstruction")
    drag_tab(win, "Reconstruction", 5)                    # to the far left
    qtbot.wait(20)
    assert win.tabs.order == ["Reconstruction", "Original", "Color Map", "Alpha"]
    xs = [win.tab_buttons[n].x() for n in win.tabs.order]
    assert xs == sorted(xs) and win.tab_buttons["Reconstruction"].isChecked()
    assert win.viewport.visible_names() == ["Reconstruction", "Original", "Color Map"]
    assert win.viewport.panes["Reconstruction"].width() == win.viewport.width()
    drag_tab(win, "Reconstruction", win.tabs.width())     # to the far right, past one that's off
    assert win.tabs.order == ["Original", "Color Map", "Alpha", "Reconstruction"]
    assert not win.undo_stack and not win.is_unsaved()
    from colormask_mapper.ui.main_window import MainWindow
    again = MainWindow(win.prefs, check_updates=False)    # "restart"
    qtbot.addWidget(again)
    assert again.tabs.order == win.tabs.order


def test_tab_drag_line_esc_and_click(win):
    tab, target = win.tab_buttons["Color Map"], win.tab_buttons["Alpha"]
    win._on_channel_clicked(1, NONE)
    drag_tab(win, "Color Map", target.x() + 5, release=False)
    line = win.tabs.drop_line
    assert line.isVisible()
    assert win.tab_buttons["Reconstruction"].geometry().right() < line.geometry().center().x() < target.x()
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert not line.isVisible() and win.selection.channels == [1]        # Esc didn't deselect
    mouse(tab, QMouseEvent.Type.MouseButtonRelease, tab.mapToGlobal(QPoint(5, 5)))
    assert win.tabs.order[1] == "Color Map" and not tab.isChecked()
    QTest.mouseClick(tab, Qt.MouseButton.LeftButton)
    assert tab.isChecked()
    QTest.mouseClick(tab, Qt.MouseButton.LeftButton)
    assert not tab.isChecked()
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert not win.selection


def test_broken_tab_order_is_repaired(qtbot):
    from colormask_mapper.ui.toolbar import TabBar
    bar = TabBar({"A": "a", "B": "b", "C": "c"}, ["C", "nonsense", "C", ""])
    qtbot.addWidget(bar)
    assert bar.order == ["C", "A", "B"]


# ---------------------------------------------------- tools on the views ------

def test_each_tool_is_in_its_place(win, qtbot):
    t, v = win.toolbar, win.view_tools
    for b in (t.import_button, t.export_button, t.undo_button, t.redo_button, t.similar_button,
              t.box_button, t.colors_button, t.fit_button, t.split_button, t.alpha_mode):
        assert t.isAncestorOf(b) and b.isVisible()
    places = {"Original": (), "Color Map": (v.detail, v.auto_button),
              "Reconstruction": (v.shift_button, v.reset_button),
              "Alpha": (v.cutoff, v.alpha_button)}
    for name in ("Color Map", "Reconstruction", "Alpha", "Original"):
        turn_on(win, qtbot, name)
        for view, tools in places.items():
            for tool in tools:
                assert win.viewport.panes[view].isAncestorOf(tool)
                assert tool.isVisible() == (view == name)


@pytest.mark.parametrize("ui", [100, 120])
@pytest.mark.parametrize("width", [0, 1920])              # 0 = as narrow as possible
def test_tools_stay_inside_their_view(win, qtbot, ui, width):
    win.prefs.ui_percent = ui
    win.apply_preferences()
    win.resize(width or win.minimumWidth(), 900)
    tabs = list(win.tab_buttons)
    for names in (tabs[1:2], tabs[1:3], tabs[1:], tabs):
        turn_on(win, qtbot, *names)
        for name in names:
            pane = win.viewport.panes[name]
            boxes = [w.rect().translated(w.mapTo(pane, QPoint(0, 0))) for w in pane._tools]
            for i, box in enumerate(boxes):
                assert pane.rect().contains(box)
                assert not any(box.intersects(other) for other in boxes[:i])
            for w in pane._tools:
                assert w.height() >= w.minimumSizeHint().height()


def test_gaps_between_the_tools_reach_the_image(win, qtbot):
    turn_on(win, qtbot, "Reconstruction")
    pane, v = win.viewport.panes["Reconstruction"], win.view_tools
    left, right = (b.mapTo(pane, QPoint(0, 0)) for b in (v.shift_button, v.reset_button))
    gap = QPoint((left.x() + v.shift_button.width() + right.x()) // 2, left.y() + 8)
    assert pane.childAt(gap) is pane.view.viewport()
    assert pane.childAt(left + QPoint(20, 8)) is v.shift_button
    below = QPoint(left.x() + 20, left.y() + v.shift_button.height() + 4)
    assert pane.childAt(below) is pane.view.viewport()


def test_edit_menu_turns_on_the_view(win, qtbot):
    assert win.tabs.on() == ["Original"]
    win.act_shift.trigger()
    assert win.tabs.on() == ["Original", "Reconstruction"] and win.color_shift.isVisible()
    win.color_shift.reject()
    win.act_alpha.trigger()
    assert win.tabs.on() == ["Original", "Reconstruction", "Alpha"]
    button, panel = win.view_tools.alpha_button, win.alpha_panel
    assert panel.isVisible()
    assert panel.pos() == button.mapToGlobal(QPoint(0, button.height() + 6))
    panel.hide()
    win.toolbar.alpha_mode.setCurrentText("Data")
    assert not win.act_alpha.isEnabled() and win.act_shift.isEnabled()


def test_slider_pills_light_up_only_under_the_mouse(win, qtbot):
    turn_on(win, qtbot, "Color Map")
    pal = win.prefs.palette()
    for pill in (win.view_tools.detail, win.k_stepper):
        def back() -> str:
            return pill.grab().toImage().pixelColor(pill.width() // 2, 2).name()
        assert back() == pal.button
        QApplication.sendEvent(pill, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
        assert back() == pal.active
        QApplication.sendEvent(pill, QEvent(QEvent.Type.Leave))
        assert back() == pal.button
