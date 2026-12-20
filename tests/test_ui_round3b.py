"""Tests for the toolbars, the window with all colors, reordering channels,
transparency in the editor, the color code format and the export names."""

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (QAbstractButton, QAbstractSlider, QApplication, QLineEdit, QScrollBar,
                               QWidget)

from colormask_mapper import palette
from colormask_mapper.ui import dialogs
from colormask_mapper.ui import widgets as W
from colormask_mapper.ui.color_list import ALL, ALL_TEXT, find_hex
from colormask_mapper.ui.color_tools import ColorPicker
from colormask_mapper.ui.dialogs import ExportDialog
from colormask_mapper.ui.preferences import PreferencesDialog
from colormask_mapper.ui.titlebar import HTCAPTION, HTCLIENT
from conftest import TWELVE, make_stripes
from test_ui_round3 import (NONE, SHIFT, open_image, pixels, show_views, shown, wait_idle,  # noqa: F401
                            win)

LEFT = Qt.MouseButton.LeftButton


def half_clear(value=102) -> Image.Image:
    """The first stripe is partly see-through."""
    alpha = np.full((10, 72), 255, dtype=np.uint8)
    alpha[:, :6] = value
    return make_stripes(TWELVE, alpha=alpha)


# ---------------------------------------------------------------- toolbars ------

def test_title_bar_buttons_and_drag_area(win):
    bar = win.title_bar
    for b in (win.import_button, win.export_button, win.undo_button, win.redo_button):
        assert b.parent() is bar
        assert bar.zone_at(b.mapTo(win, b.rect().center())) == HTCLIENT      # clickable
    right = win.redo_button.mapTo(win, QPoint(win.redo_button.width() + 60, 10))
    assert bar.zone_at(right) == HTCAPTION                                   # drags the window


def test_nothing_floats_over_the_images(win):
    for pane in win.viewport.panes.values():
        visible = [w for w in pane.children() if isinstance(w, QWidget) and w.isVisibleTo(pane)]
        assert visible == [pane.view]


@pytest.mark.parametrize("ui", [100, 120])
def test_toolbar_wraps_by_group(win, qtbot, ui):
    win.prefs.ui_percent = ui
    win.apply_preferences()
    win.resize(win.minimumWidth(), 860)
    qtbot.wait(30)
    head, bar = win.head, win.toolbar
    assert head.toolbar.geometry().bottom() < head.tabs.y()
    assert head.tabs.x() >= 0 and head.tabs.geometry().right() == head.width() - 1
    assert win.view_card.mapTo(win, QPoint(win.view_card.width(), 0)).x() <= win.width()
    for flow in bar.groups:
        host = flow.parentWidget()
        assert bar.rect().contains(host.geometry())
        for w in host.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if w.isVisible():
                assert host.rect().contains(w.geometry())


def test_tools_do_their_edit(win, qtbot):
    p, t = win.project, win.toolbar
    t.k_stepper.minus.click()
    wait_idle(qtbot, win)
    assert p.num_groups == 7
    t.detail.slider.setValue(5)
    wait_idle(qtbot, win)
    assert p.settings.detail_balance == 0.5
    p.set_output_color(0, (1, 2, 3))
    win.refresh()
    t.reset_button.click()
    assert p.output_colors[0] is None and not t.reset_button.isEnabled()
    t.auto_button.click()
    wait_idle(qtbot, win)
    assert not win.tab_buttons["Reconstruction"].isChecked()
    t.shift_button.click()
    assert win.color_shift.isVisible() and win.tab_buttons["Reconstruction"].isChecked()


def test_cutoff_in_the_toolbar(open_image, qtbot):
    win = open_image(half_clear(50))
    p, cutoff = win.project, win.toolbar.cutoff
    assert cutoff.isEnabled() and p.total_counted == 720
    cutoff.slider.setValue(60)
    assert p.settings.alpha_threshold == 60 and p.total_counted == 660
    undo = len(win.undo_stack)
    cutoff.committed.emit(60.0)                           # let go without a change: no undo step
    assert len(win.undo_stack) == undo
    for mode in ("Data", "Ignore"):
        win.toolbar.alpha_mode.setCurrentText(mode)
        assert not cutoff.isEnabled() and "Transparency" in cutoff.toolTip()
        assert not win.toolbar.alpha_button.isEnabled() and p.total_counted == 720
    win.toolbar.alpha_mode.setCurrentText("Transparency")
    assert cutoff.isEnabled() and "Only in" not in cutoff.toolTip()


def has_tooltip(w) -> bool:
    while w is not None and not w.isWindow():
        if w.toolTip():
            return True
        w = w.parentWidget()
    return False


def test_everything_has_a_tooltip(win, qtbot):
    win.show_color_list(ALL)
    win.show_color_shift()
    win._on_channel_clicked(0, NONE)
    windows = [win, win.color_list, win.color_shift, win.alpha_panel,
               ExportDialog(win.project, "x", {"mask"}, parent=win),
               PreferencesDialog(win.prefs, win.apply_preferences, win),
               ColorPicker("Pick", (1, 2, 3), (1, 2, 3), win, 255)]
    for window in windows:
        for w in window.findChildren(QWidget):
            if w.window() is not window or isinstance(w, QScrollBar) or \
                    not isinstance(w, (QAbstractButton, QAbstractSlider, QLineEdit)):
                continue
            if isinstance(w, QAbstractButton) and w.text() in ("OK", "Cancel", "Apply"):
                continue                                  # they say it all
            if isinstance(w, QAbstractButton) and w.isHidden() and not w.text():
                continue                                  # "See all" of a channel with few colors
            assert has_tooltip(w), (type(window).__name__, type(w).__name__, getattr(w, "text", str)())


def test_disabled_tools_say_why(win):
    assert "Nothing to undo" in win.undo_button.toolTip()
    win._merge([0, 1])
    assert win.undo_button.isEnabled() and win.undo_button.toolTip() == "Undo (Ctrl+Z)"


# -------------------------------------------------------------- all colors ------

def test_all_colors_window(win, qtbot):
    win.toolbar.colors_button.click()
    d, p = win.color_list, win.project
    assert d.isVisible() and d.which.currentText() == ALL_TEXT and len(d.grid.shown) == 12
    g = int(p.labels[0])
    assert palette.SLOT_NAMES[p.group_slot[g]] + " channel" in d.grid.describe(0)
    d.which.setCurrentText(palette.SLOT_NAMES[p.group_slot[g]])
    assert d.channel == g and set(d.grid.shown) == set(np.flatnonzero(p.labels == g))
    d.which.setCurrentText(ALL_TEXT)
    win._merge([0, 1])                                    # an edit: it stays on all colors
    assert d.channel == ALL and len(d.grid.shown) == 12 and len(d.which.items()) == p.num_groups + 1
    d.grid.clicked.emit(3, NONE)
    assert win.selection.colors == {3}
    d.select_button.click()
    assert len(win._selected_colors()) == 12


def test_channel_dropdown_shows_the_badges(win, monkeypatch):
    entries = []
    monkeypatch.setattr(W.RoundMenu, "show_below", lambda menu, _a: entries.extend(
        (a.text(), a.icon().isNull()) for a in menu.actions()))
    win.show_color_list(0)
    win.color_list.which.click()
    names = [palette.SLOT_NAMES[s] for s in win.project.group_slot]
    assert entries == [(ALL_TEXT, True)] + [(n, False) for n in names]


@pytest.mark.parametrize("text", ["B64131", "#b64131", "B64131FF", "#B6413180", "413", "1"])
def test_hex_search_takes_every_form(text):
    colors = np.array([[0xB6, 0x41, 0x31], [0, 0, 0]], dtype=np.uint8)
    assert find_hex(colors, text).tolist() == [True, False]


def test_hex_search_matches_text_search():
    colors = np.random.default_rng(3).integers(0, 256, (3000, 3), dtype=np.uint8)
    codes = [palette.rgb_to_hex(c) for c in colors]
    for text in ("A", "0F", "123", "00"):
        assert find_hex(colors, text).tolist() == [text in c for c in codes]
    assert not find_hex(colors, "xyz").any()


# ------------------------------------------------------------- reordering ------

def mouse(widget, kind, pos, button=LEFT) -> None:
    here = QPointF(widget.mapFromGlobal(pos))
    held = Qt.MouseButton.NoButton if kind == QMouseEvent.Type.MouseButtonRelease else button
    QApplication.sendEvent(widget, QMouseEvent(kind, here, QPointF(pos), button, held, NONE))


def drag(win, part, to_y: int, release=True) -> None:
    """Drag a card (or hex card) to height ``to_y`` of the list."""
    T = QMouseEvent.Type
    start = part.mapToGlobal(QPoint(part.width() // 2, 6))
    goal = QPoint(start.x(), win.channels.inner.mapToGlobal(QPoint(0, to_y)).y())
    mouse(part, T.MouseButtonPress, start)
    for i in range(1, 6):
        mouse(part, T.MouseMove, start + (goal - start) * i / 5)
    if release:
        mouse(part, T.MouseButtonRelease, goal)


def middle(win, place: int) -> int:
    return win.channels._hosts[place].geometry().center().y()


def test_drag_reorders(win, qtbot, tmp_path):
    p = win.project
    before = p.render_mask().tobytes(), p.colors_text(), p.colors_report()
    drag(win, win.channels.rows[0][0], middle(win, 2) + 5)           # down, by the card
    assert p.order[:4] == [1, 2, 0, 3] and not win.selection
    assert win.channels._hosts[2].isAncestorOf(win.channels.rows[0][0])
    qtbot.wait(20)
    drag(win, win.channels.rows[0][1], 0)                            # up, by the hex card
    assert p.order == list(range(8))
    win.undo()
    assert p.order[:3] == [1, 2, 0] and win.is_unsaved()
    assert (p.render_mask().tobytes(), p.colors_text(), p.colors_report()) == before
    win.show_color_shift()
    slots = [palette.SLOT_NAMES[p.group_slot[g]] for g in p.order]
    assert [d.toolTip().split(":")[0] for d in win.color_shift._dots] == slots


def test_drag_shows_a_line_and_esc_cancels(win, qtbot):
    p, card = win.project, win.channels.rows[0][0]
    win._on_channel_clicked(3, NONE)
    drag(win, card, middle(win, 4) + 5, release=False)
    line = win.channels.drop_line
    assert line.isVisible()
    assert middle(win, 4) < line.geometry().center().y() < middle(win, 5)
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert not line.isVisible() and win.selection.channels == [3]    # Esc didn't deselect
    mouse(card, QMouseEvent.Type.MouseButtonRelease, card.mapToGlobal(QPoint(5, 5)))
    assert p.order == list(range(8)) and win.selection.channels == [3] and not win.undo_stack
    QTest.keyClick(win, Qt.Key.Key_Escape)                           # back to normal
    assert not win.selection


def test_a_short_press_is_still_a_click(win):
    card = win.channels.rows[2][0]
    at = card.mapToGlobal(QPoint(card.width() // 2, 6))
    mouse(card, QMouseEvent.Type.MouseButtonPress, at)
    mouse(card, QMouseEvent.Type.MouseMove, at + QPoint(2, 2))
    mouse(card, QMouseEvent.Type.MouseButtonRelease, at + QPoint(2, 2))
    assert win.selection.channels == [2] and win.project.order == list(range(8))


def test_swatches_and_badges_do_not_start_a_drag(win):
    card = win.channels.rows[0][0]
    for part in (card.swatches[0][0], card.badge, card.merge):
        at = part.mapToGlobal(part.rect().center())
        mouse(part, QMouseEvent.Type.MouseButtonPress, at)
        mouse(part, QMouseEvent.Type.MouseMove, at + QPoint(0, 200))
        assert not win.channels.drop_line.isVisible()
        mouse(part, QMouseEvent.Type.MouseButtonRelease, at + QPoint(0, 200))


def test_the_list_scrolls_while_dragging_at_its_edge(win, qtbot):
    win.resize(1400, 640)
    qtbot.wait(30)
    bar = win.channels.verticalScrollBar()
    assert bar.maximum() > 0
    drag(win, win.channels.rows[0][0], win.channels.viewport().height() - 3, release=False)
    qtbot.waitUntil(lambda: bar.value() == bar.maximum(), timeout=5000)
    assert win.channels._drag is not None and win.channels._drag.place >= 6
    win.channels._end_drag()


# ------------------------------------------------------------ transparency ------

def test_swatches_show_transparency(open_image, qtbot):
    win = open_image(half_clear())
    p = win.project
    ci = p.color_at_pixel(1, 1)
    dot = next(d for card, _h in win.channels.rows for d, idx in card.swatches if ci in idx)
    solid = next(d for card, _h in win.channels.rows for d, idx in card.swatches if ci not in idx)
    assert dot.alpha() == 102 and solid.alpha() == 255
    image = pixels(dot.grab().toImage())[..., :3].astype(int)
    h, w = image.shape[:2]
    assert np.abs(image[h // 2, w // 4] - TWELVE[0]).max() <= 2      # the left half is solid
    assert np.abs(image[h // 3:h // 2, w // 2 + 3:w - 6] - TWELVE[0]).max() > 60
    win.show_color_list(ALL)
    assert "Alpha 40%" in win.color_list.grid.describe(ci)
    win._on_colors_clicked(np.array([ci]), NONE)
    assert "C81E1E66" in win.status.text() and "Alpha 40%" in win.status.text()
    win.toolbar.alpha_mode.setCurrentText("Data")                    # it isn't transparency now
    assert "Alpha" not in win.color_list.grid.describe(ci)


def test_alpha_text():
    assert W.alpha_text(255, 255, 255) == ""
    assert W.alpha_text(102, 102, 102) == "Alpha 40%"
    assert W.alpha_text(102, 31, 255) == "Alpha 40% (12 to 100%)"


def test_opacity_in_the_picker(win, qtbot, monkeypatch):
    show_views(win, qtbot, "Reconstruction")
    p = win.project

    def use(picker):
        assert not picker.opacity.isHidden()
        picker.opacity.slider.setValue(40)
        assert picker.alpha() == 102 and picker.hex_box.text().endswith("66")
        wait_idle(qtbot, win)
        x = int(np.flatnonzero(p.labels[p.inverse[:p.width]] == 1)[0])
        image = win.viewport.panes["Reconstruction"].view.item.pixmap().toImage()
        assert image.pixelColor(x, 3).alpha() == 102                 # live...
        assert p.output_alpha[1] == 255                              # ...but not an edit yet
        return ColorPicker.DialogCode.Accepted
    monkeypatch.setattr(ColorPicker, "exec", use)
    win.channels.hexClicked.emit(1, NONE)
    want = palette.rgb_to_hex(p.output_rgb(1)) + "66"
    assert p.output_alpha[1] == 102 and p.output_colors[1] is None
    assert win.channels.rows[1][1].text.text() == want + "*" and win.is_unsaved()
    win.channels.hexClicked.emit(1, SHIFT)
    assert QGuiApplication.clipboard().text() == want
    win.undo()
    assert p.output_alpha[1] == 255 and not win.is_unsaved()
    win.redo()
    win.toolbar.reset_button.click()
    assert p.output_alpha[1] == 255


def test_picker_codes_with_alpha(qtbot):
    d = ColorPicker("Pick", (200, 100, 50), (200, 100, 50), alpha=255)
    qtbot.addWidget(d)
    d.hex_box.textEdited.emit("#0080FF40")
    assert d.color() == (0, 128, 255) and d.alpha() == 0x40
    d.hex_box.textEdited.emit("FF0000")                              # says nothing about opacity
    assert d.color() == (255, 0, 0) and d.alpha() == 0x40
    d.original_dot.clicked.emit(None)
    assert d.alpha() == 255
    tint = ColorPicker("Tint", (200, 100, 50))
    qtbot.addWidget(tint)
    assert tint.opacity.isHidden()


def test_alpha_view_matches_the_mask(open_image, qtbot):
    win = open_image(half_clear())
    assert not win.tab_buttons["Alpha"].isChecked()                  # off by default
    show_views(win, qtbot, "Alpha")
    for mode in ("Transparency", "Data", "Ignore"):
        win.toolbar.alpha_mode.setCurrentText(mode)
        wait_idle(qtbot, win)
        mask = np.asarray(win.project.render_mask())[..., 3]
        assert np.array_equal(shown(win, "Alpha")[..., 0], mask), mode
    win._on_colors_clicked(np.array([win.project.color_at_pixel(1, 1)]), NONE)
    wait_idle(qtbot, win)
    row = shown(win, "Alpha")[3]
    assert tuple(row[3]) == (255, 255, 255) and row[40].max() < 130


def test_data_mode_shows_invisible_pixels(open_image, qtbot):
    win = open_image(half_clear(0))
    win.toolbar.alpha_mode.setCurrentText("Data")
    wait_idle(qtbot, win)
    assert tuple(shown(win, "Original")[3, 3]) == TWELVE[0]


# ------------------------------------------------------------- color codes ------

@pytest.mark.parametrize("style", list(palette.CODE_STYLES))
def test_color_codes_everywhere(win, style):
    win.prefs.code_style = style
    win.apply_preferences()
    p = win.project
    want = palette.color_code(p.output_rgb(0), 255, style)
    card = win.channels.rows[0][1]
    assert card.text.text() == want
    assert card.text.sizeHint().width() <= card.swatch.width()       # it fits
    win.channels.hexClicked.emit(0, SHIFT)
    assert QGuiApplication.clipboard().text() == want
    win.copy_all_hex()
    assert want in QGuiApplication.clipboard().text().replace("\t", "\n").splitlines()
    win._on_colors_clicked(np.array([0]), NONE)
    code = palette.color_code(p.colors[0], 255, style)
    assert win.status.text().startswith(code + " ")
    win.show_color_list(0)
    assert win.color_list.grid.describe(0).startswith(code + " ")


def test_color_code_preference(win):
    d = PreferencesDialog(win.prefs, win.apply_preferences, win)
    d.code_box.setCurrentText("#B64131FF")
    assert win.prefs.code_style == "#hexa"
    assert win.channels.rows[0][1].text.text().startswith("#")
    d.reject()
    assert win.prefs.code_style == "hex" and not win.channels.rows[0][1].text.text().startswith("#")


# ------------------------------------------------------------ export names ------

def test_export_names(win, qtbot, tmp_path, monkeypatch):
    seen = []

    def use(dlg):
        seen.append(dlg.names["mask"].text())
        dlg.folder.setText(str(tmp_path))
        assert dlg.endings["mask"].text() == ".png" and dlg.endings["colors_txt"].text() == ".txt"
        for bad, why in (("", "name"), ("a?b", "?"), ("image", "original")):
            dlg.names["mask"].setText(bad)
            assert not dlg.ok.isEnabled() and why in dlg.problem.text()
        dlg.names["mask"].setText("Mine")
        dlg.toggles["reconstruction"].setChecked(True)
        dlg.names["reconstruction"].setText("mine")
        assert not dlg.ok.isEnabled()                                # the same name twice
        dlg.toggles["reconstruction"].setChecked(False)
        assert dlg.ok.isEnabled() and not dlg.problem.text()
        return ExportDialog.DialogCode.Accepted
    monkeypatch.setattr(ExportDialog, "exec", use)
    win.export_dialog()
    wait_idle(qtbot, win)
    assert (tmp_path / "Mine.png").exists() and not (tmp_path / "image_mask.png").exists()
    win.export_dialog()
    wait_idle(qtbot, win)
    win.open_image(tmp_path / "image.png")                           # opened again: the defaults
    wait_idle(qtbot, win)
    win.export_dialog()
    assert seen == ["image_mask", "Mine", "image_mask"]


def test_export_asks_before_replacing(win, tmp_path, monkeypatch):
    asked = []
    answer = ["Cancel"]
    monkeypatch.setattr(dialogs, "choose", lambda *args: asked.append(args[2]) or answer[0])
    (tmp_path / "Mine.png").write_bytes(b"x")
    (tmp_path / "image_mask.png").write_bytes(b"x")
    d = ExportDialog(win.project, str(tmp_path), {"mask"}, parent=win)
    d.show()
    d.names["mask"].setText("Mine")
    d.accept()
    assert d.isVisible() and "Mine.png" in asked[0]
    answer[0] = "Replace"
    d.accept()
    assert not d.isVisible() and len(asked) == 2
    d = ExportDialog(win.project, str(tmp_path), {"mask"}, parent=win)
    d.accept()                                                       # the default name: no question
    assert len(asked) == 2


def test_export_opacity_switch(win, tmp_path):
    p = win.project
    d = ExportDialog(p, str(tmp_path), {"mask"}, parent=win)
    assert not d.opacity.isEnabled() and "solid" in d.opacity.toolTip()
    p.set_output_alpha(0, 100)
    d = ExportDialog(p, str(tmp_path), {"mask"}, parent=win)
    assert d.opacity.isEnabled() and not d.options()["opacity_in_mask"]
    d.opacity.setChecked(True)
    assert d.options()["opacity_in_mask"]
    p.set_alpha_options(mode="data")
    assert not ExportDialog(p, str(tmp_path), {"mask"}, parent=win).opacity.isEnabled()
