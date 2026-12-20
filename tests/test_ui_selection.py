"""Tests for selecting: clicks in the views and the panel, Shift, the toolbar's
tools, the selection bar, shades and the "See all" window.

Mouse tests click the real widgets, so they also cover which widget gets the click.
"""

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from colormask_mapper import palette
from colormask_mapper.ui.preferences import Prefs
from colormask_mapper.ui.selection import Selection
from conftest import TWELVE, make_stripes

LEFT, RIGHT = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
SHIFT = Qt.KeyboardModifier.ShiftModifier


def wait_idle(qtbot, w):
    runners = (w.jobs, w.renders, w.overlays, w.stats)
    qtbot.waitUntil(lambda: not any(r.busy for r in runners), timeout=20_000)
    qtbot.wait(20)
    qtbot.waitUntil(lambda: not any(r.busy for r in runners), timeout=20_000)


def open_window(qtbot, tmp_path, image):
    from colormask_mapper.ui.main_window import MainWindow
    w = MainWindow(Prefs(QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)),
                   check_updates=False)
    qtbot.addWidget(w)
    w.resize(1400, 860)
    w.show()
    image.save(tmp_path / "image.png")
    w.open_image(tmp_path / "image.png")
    qtbot.waitUntil(lambda: w.project is not None, timeout=20_000)
    wait_idle(qtbot, w)
    return w


@pytest.fixture
def win(qtbot, tmp_path):
    return open_window(qtbot, tmp_path, make_stripes(TWELVE))


@pytest.fixture
def noisy(qtbot, tmp_path):
    rng = np.random.default_rng(1)
    arr = rng.integers(60, 190, (60, 80, 3), dtype=np.uint8)
    return open_window(qtbot, tmp_path, Image.fromarray(arr, "RGB"))


def click_pixel(win, x, y=3, mods=Qt.KeyboardModifier.NoModifier, view="Original"):
    v = win.viewport.panes[view].view
    QTest.mouseClick(v.viewport(), LEFT, mods, v.mapFromScene(x + 0.5, y + 0.5))


def stripe(i):
    """An x inside stripe ``i`` of the test image."""
    return 6 * i + 3


# --------------------------------------------------- the rules, without Qt ------

LABELS = np.array([0, 0, 0, 1, 1, 2])


def test_selection_rules():
    s = Selection()
    s.click_channel(1)
    s.click_channel(1)                                    # again: deselects
    assert not s
    s.click_channel(1)
    s.click_channel(2, add=True)
    s.click_colors(LABELS, [0], add=True)                 # channels and colors together
    assert (s.channels, s.colors) == ([1, 2], {0})
    assert s.lit(LABELS).tolist() == [True, False, False, True, True, True]
    assert s.describe() == "2 channels + 1 color"
    s.click_colors(LABELS, [1])                           # plain click starts over
    assert (s.channels, s.colors) == ([], {1})


def test_shift_click_takes_a_color_out_of_a_selected_channel():
    s = Selection([0, 1])
    s.click_colors(LABELS, [1], add=True)
    assert s.lit(LABELS).tolist() == [True, False, True, True, True, False]


def test_selection_follows_renumbered_channels():
    s = Selection([2, 0])
    s.follow(LABELS, np.array([0, 0, 0, 0, 0, 1]))        # channel 1 merged into 0
    assert s.channels == [1, 0]


# ------------------------------------------------------------- the views ------

def test_click_a_pixel_highlights_its_color(win, qtbot):
    p = win.project
    click_pixel(win, stripe(4))
    ci = p.color_at_pixel(stripe(4), 3)
    assert win.selection.colors == {ci} and win.selection.channels == []
    assert "60 pixels" in win.status.text() and "0028C8" not in win.status.text()
    assert "1E28C8" in win.status.text()
    wait_idle(qtbot, win)
    overlay = win.viewport.panes["Original"].view.overlay.pixmap().toImage()
    for i in range(12):
        assert (overlay.pixelColor(stripe(i), 3).alpha() > 0) == (i != 4)
    click_pixel(win, stripe(4))                           # the same one again
    assert not win.selection
    assert win.viewport.panes["Original"].view.overlay.pixmap().isNull()


def test_color_map_pixels_select_the_channel(win, qtbot):
    win.tab_buttons["Color Map"].setChecked(True)
    wait_idle(qtbot, win)
    g = win.project.group_at_pixel(stripe(2), 3)
    click_pixel(win, stripe(2), view="Color Map")
    assert win.selection.channels == [g]
    click_pixel(win, stripe(2))                           # a pixel of the selected channel
    assert not win.selection


def test_empty_area_and_escape_deselect(win):
    click_pixel(win, stripe(1))
    click_pixel(win, -3, mods=SHIFT)                      # Shift: a near miss changes nothing
    assert win.selection
    click_pixel(win, -3)
    assert not win.selection
    click_pixel(win, stripe(1))
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert not win.selection


def test_shift_click_adds_and_removes_pixels(win):
    a, b = (win.project.color_at_pixel(stripe(i), 3) for i in (0, 5))
    click_pixel(win, stripe(0))
    click_pixel(win, stripe(5), mods=SHIFT)
    assert win.selection.colors == {a, b}
    click_pixel(win, stripe(0), mods=SHIFT)
    assert win.selection.colors == {b}


def drag(view, start, end, mods=Qt.KeyboardModifier.NoModifier):
    a, b = view.mapFromScene(*start), view.mapFromScene(*end)
    port = view.viewport()
    QTest.mousePress(port, LEFT, mods, a)
    QTest.mouseMove(port, QPoint((a.x() + b.x()) // 2, b.y()))
    QTest.mouseMove(port, b)
    QTest.mouseRelease(port, LEFT, mods, b)


def test_shift_drag_pans_and_selects_nothing(win):
    view = win.viewport.panes["Original"].view
    view.set_zoom(60)                                     # enough to pan
    before = view.horizontalScrollBar().value()
    drag(view, (30, 5), (27, 5), SHIFT)
    assert view.horizontalScrollBar().value() != before and not win.selection


def test_box_select(win, qtbot):
    win.toolbar.box_button.click()
    view = win.viewport.panes["Original"].view
    p = win.project
    drag(view, (stripe(1), 2), (stripe(3), 7))
    assert win.selection.colors == {p.color_at_pixel(stripe(i), 3) for i in (1, 2, 3)}
    drag(view, (stripe(6), 2), (stripe(7), 7), SHIFT)
    assert len(win.selection.colors) == 5
    drag(view, (stripe(1), 2), (stripe(2), 7))            # plain: starts over
    assert len(win.selection.colors) == 2
    QTest.keyClick(win, Qt.Key.Key_Escape)                # deselects...
    assert not win.selection and win.toolbar.tool() == "box"
    QTest.keyClick(win, Qt.Key.Key_Escape)                # ...then puts the tool away
    assert win.toolbar.tool() == "pick"


def test_select_similar_and_its_slider(win):
    p = win.project
    win.toolbar.similar_button.click()
    assert win.toolbar.tolerance.isVisible()
    win.toolbar.tolerance.setValue(1)
    click_pixel(win, stripe(0))
    assert len(win.selection.colors) == 1
    win.toolbar.tolerance.slider.setValue(12)             # redoes the pick, wider
    assert win.selection.colors == {p.color_at_pixel(stripe(i), 3) for i in (0, 1)}   # both reds
    click_pixel(win, stripe(2), mods=SHIFT)               # plus both greens
    assert len(win.selection.colors) == 4
    win.toolbar.box_button.click()                        # one tool at a time
    assert not win.toolbar.similar_button.isChecked() and not win.toolbar.tolerance.isVisible()


# ------------------------------------------------------------- the panel ------

def test_cards(win):
    cards = [card for card, _hex in win.channels.rows]
    spot = QPoint(cards[0].width() // 2, 4)               # above the name pill
    QTest.mouseClick(cards[0], LEFT, pos=spot)
    QTest.mouseClick(cards[2], LEFT, SHIFT, spot)
    assert win.selection.channels == [0, 2]
    assert [c.property("card") for c in cards[:3]] == ["selected", "dark", "selected"]
    QTest.mouseClick(cards[0], LEFT, SHIFT, spot)
    QTest.mouseClick(cards[2], LEFT, pos=spot)
    assert not win.selection


def test_swatch_click_highlights_and_marks(win):
    g = next(g.index for g in win.project.groups() if len(g.member_idx) > 1)
    card = win.channels.rows[g][0]
    (dot, idx), (other, _idx) = card.swatches[:2]
    QTest.mouseClick(dot, LEFT)
    assert win.selection.colors == {int(idx[0])} and win.selection.channels == []
    assert dot._outline is not None and card.badge._outline is not None and other._outline is None
    QTest.mouseClick(dot, LEFT)
    assert not win.selection and dot._outline is None


def test_swatch_right_click_opens_the_move_menu(win, monkeypatch):
    from colormask_mapper.ui.widgets import RoundMenu
    seen = []
    monkeypatch.setattr(RoundMenu, "show_below",
                        lambda self, anchor: seen.extend(a.text() for a in self.actions()))
    QTest.mouseClick(win.channels.rows[0][0].swatches[0][0], RIGHT)
    assert seen[0].startswith("Move 0F0F0F") and seen[-1] == "New channel"
    assert not win.selection


@pytest.mark.parametrize("selected", [[], [0], [1]])
def test_swapping_with_the_badge_leaves_the_selection(win, monkeypatch, selected):
    from colormask_mapper.ui.widgets import RoundMenu
    win.selection.channels = list(selected)
    slots = list(win.project.group_slot)

    def pick(menu, anchor):
        next(a for a in menu.actions() if a.text().startswith(palette.SLOT_NAMES[slots[1]])).trigger()
    monkeypatch.setattr(RoundMenu, "show_below", pick)
    QTest.mouseClick(win.channels.rows[0][0].badge, LEFT)
    assert win.project.group_slot[:2] == [slots[1], slots[0]]
    assert win.selection.channels == selected


# --------------------------------------------- the selection bar, undo, redo ------

def test_selection_bar_merges_channels(win):
    p, bar = win.project, win.viewport.selection_bar
    labels = p.labels.copy()
    win._on_channel_clicked(5, Qt.KeyboardModifier.NoModifier)
    assert bar.isVisible() and not bar.merge_button.isVisible()
    for g in (1, 3):
        win._on_channel_clicked(g, SHIFT)
    assert "3 channels" in bar.text.text() and bar.merge_button.isVisible()
    slot = p.group_slot[5]
    bar.merge_button.click()
    assert p.num_groups == 6
    merged = np.unique(p.labels[np.isin(labels, [1, 3, 5])])
    assert len(merged) == 1 and p.group_slot[merged[0]] == slot      # into the first one picked
    win.undo()
    assert np.array_equal(p.labels, labels)
    win.redo()
    assert p.num_groups == 6
    assert not win.act_redo.isEnabled() and win.act_undo.isEnabled()


def test_selection_bar_new_channel(win):
    p = win.project
    win._merge([0, 1])
    win._merge([0, 1])
    n = p.num_groups
    click_pixel(win, stripe(4))
    click_pixel(win, stripe(8), mods=SHIFT)
    win.viewport.selection_bar.new_button.click()
    a, b = p.group_at_pixel(stripe(4), 3), p.group_at_pixel(stripe(8), 3)
    assert a == b and p.num_groups <= n + 1
    assert sorted(p.group_members(a).tolist()) == sorted(win.selection.colors)


def test_failed_edit_changes_nothing(win):
    p = win.project
    g = next(g.index for g in p.groups() if len(g.member_idx) > 1)
    before = p.labels.copy()
    win._move_colors(p.group_members(g)[:1], -1)          # all 8 channels are in use
    assert np.array_equal(p.labels, before) and not win.undo_stack
    assert "8 channels" in win.status.text()


def test_a_new_edit_clears_redo(win):
    win._merge([0, 1])
    win.undo()
    assert win.redo_stack
    win._merge([2, 3])
    assert not win.redo_stack


def test_toolbar_moves_above_the_tabs_when_narrow(win, qtbot):
    win.head.resize(win.head.toolbar.sizeHint().width() + win.head.tabs.width() + 40, win.head.height())
    tall = win.head.height()
    assert tall == win.head.tabs.height()                 # side by side
    win.head.resize(win.head.tabs.sizeHint().width() + 60, tall)
    assert win.head.height() > tall
    assert win.head.toolbar.geometry().bottom() < win.head.tabs.y()
    assert win.head.tabs.geometry().bottom() == win.head.height() - 1


# ------------------------------------------------- hundreds of colors ------

def test_busy_channels_show_shades(noisy):
    p = noisy.project
    for g, (card, _hex) in enumerate(noisy.channels.rows):
        assert 0 < len(card.swatches) <= 24
        together = np.concatenate([idx for _dot, idx in card.swatches])
        assert sorted(together.tolist()) == sorted(p.group_members(g).tolist())
        assert card.see_all.isVisibleTo(card)
    dot, idx = max(noisy.channels.rows[0][0].swatches, key=lambda s: len(s[1]))
    QTest.mouseClick(dot, LEFT)
    assert noisy.selection.colors == set(idx.tolist()) and len(idx) > 1


def test_see_all_window(noisy, qtbot):
    p = noisy.project
    noisy.channels.rows[0][0].see_all.click()
    d = noisy.color_list
    assert d is not None and d.isVisible() and len(d.grid.shown) == len(p.group_members(0))
    d.sort.setCurrentText("Lightness")
    assert np.all(np.diff(p.colors_lab[d.grid.shown][:, 0]) >= 0)
    cell, x = d.grid.cell(), d.grid._left()
    QTest.mouseClick(d.grid.viewport(), LEFT, pos=QPoint(x + cell // 2, cell // 2))
    QTest.mouseClick(d.grid.viewport(), LEFT, SHIFT, QPoint(x + cell * 3 // 2, cell // 2))
    assert noisy.selection.colors == set(d.grid.shown[:2].tolist())
    from colormask_mapper import palette
    code = palette.rgb_to_hex(p.colors[d.grid.shown[5]])
    d.search.setText("#" + code.lower())
    assert [palette.rgb_to_hex(p.colors[i]) for i in d.grid.shown] == [code]
    d.select_button.click()
    assert len(noisy.selection.colors) == 1
    d.search.clear()
    noisy._merge([1, 0])                                  # the window follows its channel
    assert d.channel == 0 and len(d.grid.shown) == len(p.group_members(0))


def test_selection_bar_shows_all_its_buttons_when_narrow(win, qtbot):
    win.resize(1000, 640)
    win._on_channel_clicked(0, Qt.KeyboardModifier.NoModifier)
    win._on_channel_clicked(1, SHIFT)
    qtbot.wait(60)
    bar = win.viewport.selection_bar
    assert win.viewport.rect().contains(bar.geometry())
    for b in (bar.move_button, bar.new_button, bar.merge_button, bar.clear_button):
        assert bar.rect().contains(b.geometry())


def _pixels(pixmap):
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB32)
    return np.frombuffer(image.constBits(), np.uint32).reshape(image.height(), image.width()).copy()


def test_clear_button_removes_the_dimming_from_the_screen(qtbot, noisy):
    """The Clear button hides the bar it's on, which repaints part of the view
    below (the image has to reach under it). The rest must be redrawn too.
    ``grab()`` always draws anew, so compare it with what's really on screen."""
    for name, tab in noisy.tab_buttons.items():
        tab.setChecked(name == "Color Map")
    wait_idle(qtbot, noisy)
    noisy._on_colors_clicked(np.array([0]), Qt.KeyboardModifier.NoModifier)
    wait_idle(qtbot, noisy)
    QTest.mouseClick(noisy.viewport.selection_bar.clear_button, LEFT)
    wait_idle(qtbot, noisy)
    qtbot.wait(100)
    view = noisy.viewport.panes["Color Map"].view
    corner = view.mapTo(noisy, QPoint(0, 0))
    area = np.s_[corner.y():corner.y() + view.height(), corner.x():corner.x() + view.width()]
    shown = _pixels(noisy.screen().grabWindow(noisy.winId()))[area]
    assert np.array_equal(shown, _pixels(noisy.grab())[area])
