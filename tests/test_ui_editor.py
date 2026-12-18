"""Tests for the Qt editor: viewport, split panes, rendering, channel panel, undo.

These drive the real window "offscreen" (see conftest.py). Slow work runs on
worker threads, so tests that open an image wait for the job with
``qtbot.waitUntil`` before checking anything.
"""

import numpy as np
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QGuiApplication

from colormask_mapper import palette
from colormask_mapper.ui.app import make_app
from colormask_mapper.ui.preferences import Prefs
from conftest import TWELVE, make_stripes


@pytest.fixture(autouse=True, scope="module")
def app():
    return make_app()


@pytest.fixture
def window(qtbot, tmp_path):
    from colormask_mapper.ui.main_window import MainWindow
    prefs = Prefs(QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat))
    w = MainWindow(prefs, check_updates=False)
    qtbot.addWidget(w)
    w.resize(1400, 860)
    w.show()
    return w


def wait_idle(qtbot, w):
    """Wait until no job or render is running and the views are drawn."""
    qtbot.waitUntil(lambda: not w.jobs.busy and not w.renders.busy, timeout=15_000)
    qtbot.wait(20)
    qtbot.waitUntil(lambda: not w.renders.busy, timeout=15_000)


@pytest.fixture
def opened(window, qtbot, tmp_path):
    path = tmp_path / "stripes.png"
    make_stripes(TWELVE).save(path)
    window.open_image(path)
    qtbot.waitUntil(lambda: window.project is not None, timeout=15_000)
    wait_idle(qtbot, window)
    return window


# -------------------------------------------------------------- render ------

def test_render_views_match_the_project(opened):
    from colormask_mapper.ui.main_window import render_views
    p = opened.project
    inp = opened._render_input()
    inp.views = ("Original", "Color Map", "Reconstruction")
    out = render_views(inp)
    mask = out["Color Map"]
    assert (mask.width(), mask.height()) == (p.width, p.height)
    # The first pixel of the mask is the slot color of its channel.
    g = p.group_at_pixel(0, 0)
    expected = palette.SLOT_RGB[p.group_slot[g]]
    c = mask.pixelColor(0, 0)
    assert (c.red(), c.green(), c.blue()) == expected
    assert "overlay" not in out                       # nothing selected


def test_ignore_alpha_shows_the_original_opaque(window, qtbot, tmp_path):
    from colormask_mapper.ui.main_window import render_views
    alpha = np.full((10, 6 * len(TWELVE)), 255, np.uint8)
    alpha[:, :6] = 0                                  # first stripe transparent
    path = tmp_path / "alpha.png"
    make_stripes(TWELVE, alpha=alpha).save(path)
    window.open_image(path)
    qtbot.waitUntil(lambda: window.project is not None, timeout=15_000)
    wait_idle(qtbot, window)
    inp = window._render_input()
    assert render_views(inp)["Original"].pixelColor(0, 0).alpha() == 0
    window.ignore_alpha_buttons[0].setChecked(True)
    assert window.project.settings.ignore_alpha
    assert all(b.isChecked() for b in window.ignore_alpha_buttons)   # both pills agree
    assert not window.alpha_group.isVisible()                        # cutoff hidden
    inp = window._render_input()
    assert render_views(inp)["Original"].pixelColor(0, 0).alpha() == 255


def test_selection_dims_the_other_channels(opened):
    from colormask_mapper.ui.main_window import render_views
    opened.select(0)
    inp = opened._render_input()
    out = render_views(inp)
    p = opened.project
    overlay = out["overlay"]
    for x in range(0, p.width, 6):
        dimmed = overlay.pixelColor(x, 0).alpha() > 0
        assert dimmed == (p.group_at_pixel(x, 0) != 0)


# ------------------------------------------------------------ viewport ------

def test_tabs_split_the_viewport_evenly(opened, qtbot):
    opened.tab_buttons["Color Map"].setChecked(True)
    opened.tab_buttons["Reconstruction"].setChecked(True)
    qtbot.wait(50)
    names = opened.viewport.visible_names()
    assert names == ["Original", "Color Map", "Reconstruction"]
    widths = [opened.viewport.panes[n].width() for n in names]
    assert max(widths) - min(widths) <= 2


def test_last_tab_cannot_be_turned_off(opened):
    opened.tab_buttons["Color Map"].setChecked(True)   # turn one on before the others off
    for name, b in opened.tab_buttons.items():
        b.setChecked(name == "Color Map")
    assert opened.viewport.visible_names() == ["Color Map"]
    opened.tab_buttons["Color Map"].setChecked(False)
    assert opened.tab_buttons["Color Map"].isChecked()


def test_zoom_is_shared_between_panes(opened, qtbot):
    opened.tab_buttons["Color Map"].setChecked(True)
    wait_idle(qtbot, opened)
    a = opened.viewport.panes["Original"].view
    b = opened.viewport.panes["Color Map"].view
    assert a.has_image() and b.has_image()
    a.set_zoom(a.zoom() * 2)
    a.viewChanged.emit()
    assert b.zoom() == pytest.approx(a.zoom())


def test_wheel_zoom_is_clamped(opened):
    from colormask_mapper.ui.viewport import MAX_ZOOM
    view = opened.viewport.panes["Original"].view
    view.set_zoom(10_000)
    assert view.zoom() == pytest.approx(MAX_ZOOM)


def test_clicking_a_pixel_selects_its_channel(opened, qtbot):
    view = opened.viewport.panes["Original"].view
    p = opened.project
    target = view.mapFromScene(3.5, 3.5)             # inside the first stripe
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=target)
    assert opened.selected == p.group_at_pixel(3, 3)


# ------------------------------------------------------- channel panel ------

def test_panel_has_one_row_per_channel(opened):
    p = opened.project
    assert len(opened.channels.rows) == p.num_groups
    card, hexcard = opened.channels.rows[0]
    assert card.name.text() == palette.SLOT_NAMES[p.group_slot[0]]
    assert hexcard.text.text().startswith(palette.rgb_to_hex(p.representative_rgb(0)))


def test_merge_then_undo(opened):
    p = opened.project
    before = p.num_groups
    opened.channels.mergeRequested.emit(0, 1)
    assert p.num_groups == before - 1
    assert len(opened.channels.rows) == before - 1
    opened.undo()
    assert p.num_groups == before


def test_split_and_move_color(opened):
    p = opened.project
    opened.channels.mergeRequested.emit(0, 1)         # make room for new channels
    n = p.num_groups
    big = max(range(n), key=lambda g: len(p.groups()[g].member_idx))
    opened.channels.splitRequested.emit(big)
    assert p.num_groups == n + 1
    color = int(p.groups()[0].member_idx[0])
    dst = 1
    opened.channels.moveColorRequested.emit(color, dst)
    assert int(p.labels[color]) == dst or p.num_groups < n + 1   # moved (or emptied & removed)


def test_move_color_to_new_channel_when_full_reports(opened):
    p = opened.project
    while p.num_groups < 8:
        big = max(range(p.num_groups), key=lambda g: len(p.groups()[g].member_idx))
        if len(p.groups()[big].member_idx) < 2:
            break
        p.split_group(big)
    opened.refresh()
    if p.num_groups == 8:
        before = len(opened.undo_stack)
        opened.channels.moveColorRequested.emit(int(p.groups()[0].member_idx[0]), -1)
        assert len(opened.undo_stack) == before        # failed edit left no undo step
        assert opened.status.text()                    # and said why


def test_shift_click_hex_copies(opened):
    p = opened.project
    opened.channels.hexClicked.emit(0, Qt.KeyboardModifier.ShiftModifier)
    assert QGuiApplication.clipboard().text() == palette.rgb_to_hex(p.representative_rgb(0))


def test_swatch_hover_shows_preview(opened, qtbot):
    card, _hex = opened.channels.rows[0]
    dot = card.tray.findChildren(type(card.badge))[0]
    dot.hovered.emit(True)
    assert opened.channels.preview.isVisible()
    dot.hovered.emit(False)
    assert not opened.channels.preview.isVisible()


def test_slot_change_swaps(opened):
    p = opened.project
    a, b = p.group_slot[0], p.group_slot[1]
    opened.channels.slotRequested.emit(0, b)
    assert (p.group_slot[0], p.group_slot[1]) == (b, a)


def test_channels_stepper_reassigns(opened, qtbot):
    opened.k_stepper.setValue(3)
    opened.k_stepper.valueChanged.emit(3)
    wait_idle(qtbot, opened)
    assert opened.project.num_groups == 3
    opened.undo()
    assert opened.project.num_groups == 8


def test_export_dialog_values(window, tmp_path):
    from colormask_mapper.ui.main_window import ExportDialog
    dlg = ExportDialog(str(tmp_path), "tga")
    assert dlg.values() == (str(tmp_path), "tga", False, True)
    dlg.fmt.setCurrentText("PNG")
    assert not dlg.rle.isEnabled()


def test_export_writes_files(opened, qtbot, tmp_path):
    p = opened.project
    out = tmp_path / "out"
    opened.jobs.run(lambda: p.export(out, image_format="tga"),
                    lambda paths: opened._exported(str(out), paths),
                    lambda exc: pytest.fail(str(exc)), "Exporting...")
    wait_idle(qtbot, opened)
    assert any(f.suffix == ".tga" for f in out.iterdir())
    assert "Exported" in opened.status.text()


def test_busy_disables_editing(opened):
    opened._on_busy(True)
    try:
        assert not opened.channels.isEnabled()
        assert not opened.act_undo.isEnabled()
    finally:
        opened._on_busy(False)
    assert opened.channels.isEnabled()


def test_flow_layout_wraps(qtbot):
    from PySide6.QtWidgets import QPushButton, QWidget
    from colormask_mapper.ui.widgets import FlowLayout
    host = QWidget()
    qtbot.addWidget(host)
    lay = FlowLayout(host, spacing=4)
    for i in range(6):
        b = QPushButton(f"Button {i}")
        b.setFixedSize(100, 20)
        lay.addWidget(b)
    assert lay.heightForWidth(1000) == 20
    assert lay.heightForWidth(210) == 3 * 20 + 2 * 4      # two per line
