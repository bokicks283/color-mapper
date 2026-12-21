"""Tests for the color picker, Color Shift, the alpha panel, Export and project files."""

import json

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog

from color_mapper import palette
from color_mapper.ui import main_window
from color_mapper.ui.color_tools import ColorPicker
from color_mapper.ui.dialogs import ExportDialog
from color_mapper.ui.render import DIM
from color_mapper.core import read_project
from conftest import TWELVE, make_stripes
from test_ui_selection import click_pixel, open_window, stripe, wait_idle

SHIFT = Qt.KeyboardModifier.ShiftModifier


@pytest.fixture
def win(qtbot, tmp_path):
    alpha = np.full((10, 6 * len(TWELVE)), 255, np.uint8)
    alpha[:, :6] = 100
    w = open_window(qtbot, tmp_path, make_stripes(TWELVE, alpha=alpha))
    w.tab_buttons["Reconstruction"].setChecked(True)
    wait_idle(qtbot, w)
    return w


def shown(win, x, view="Reconstruction"):
    """The color a view shows at pixel (x, 3)."""
    return win.viewport.panes[view].view.item.pixmap().toImage().pixelColor(x, 3)


def rgb(c):
    return (c.red(), c.green(), c.blue())


# ------------------------------------------------------------ picker ------

def test_picker(qtbot):
    d = ColorPicker("Pick", (200, 100, 50), original=(10, 20, 30))
    qtbot.addWidget(d)
    seen = []
    d.changed.connect(seen.append)
    d.hex_box.textEdited.emit("#0080F")                   # incomplete: ignored
    assert not seen
    d.hex_box.textEdited.emit("#0080FF")
    assert (*d.color(), 255) == seen[-1] == (0, 128, 255, 255)
    d.square.dragged.emit(1.0, 1.0)                       # bottom: black
    assert d.color() == (0, 0, 0) and d.hex_box.text() == "000000"
    d.square.dragged.emit(1.0, 0.0)                       # the hue survived being black
    assert d.color() == (0, 128, 255)
    d.original_dot.clicked.emit(None)
    assert d.color() == (10, 20, 30)


@pytest.mark.parametrize("ok", [True, False])
def test_editing_a_channel_color(win, qtbot, monkeypatch, ok):
    p = win.project
    original, x = p.representative_rgb(2), int(np.flatnonzero(p.labels[p.inverse] == 2)[-1] % p.width)

    def use(picker):
        picker.set_color((1, 2, 3))
        wait_idle(qtbot, win)
        assert rgb(shown(win, x)) == (1, 2, 3)            # live preview...
        assert p.output_rgb(2) == original                # ...without touching the project
        return ColorPicker.DialogCode.Accepted if ok else ColorPicker.DialogCode.Rejected
    monkeypatch.setattr(ColorPicker, "exec", use)
    win.channels.hexClicked.emit(2, Qt.KeyboardModifier.NoModifier)
    wait_idle(qtbot, win)
    text = win.channels.rows[2][1].text.text()
    if not ok:
        assert p.output_rgb(2) == original == rgb(shown(win, x)) and not win.undo_stack
        assert text == palette.rgb_to_hex(original)
        return
    assert p.output_rgb(2) == (1, 2, 3) == rgb(shown(win, x)) and text == "010203*"
    win.channels.hexClicked.emit(2, SHIFT)
    assert QGuiApplication.clipboard().text() == "010203"
    win.undo()
    assert p.output_rgb(2) == original
    win.redo()
    win.channels.resetColorRequested.emit(2)
    assert p.output_rgb(2) == original and not win.view_tools.reset_button.isEnabled()


# ------------------------------------------------------- Color Shift ------

def test_shift_only_the_chosen_channels(win, qtbot):
    p = win.project
    before = [p.output_rgb(g) for g in range(p.num_groups)]
    win._on_channel_clicked(1, Qt.KeyboardModifier.NoModifier)
    win.show_color_shift()
    d = win.color_shift
    assert d is not None and not d.badges.all_button.isChecked()
    d.badges.dots[3].clicked.emit(None)                         # in the window
    win._on_channel_clicked(4, SHIFT)                     # or in the panel
    assert win._targets() == [1, 3, 4]
    d.brightness.slider.setValue(-50)
    wait_idle(qtbot, win)
    overlay = win.viewport.panes["Original"].view.overlay.pixmap().toImage()
    for i in range(12):                                   # the other channels stay dimmed
        chosen = p.group_at_pixel(stripe(i), 3) in (1, 3, 4)
        assert (overlay.pixelColor(stripe(i), 3).alpha() == DIM) == (not chosen)
    assert [p.output_rgb(g) for g in range(p.num_groups)] == before
    win._on_channel_clicked(4, SHIFT)                     # take one out again
    assert set(win.preview_colors) <= {1, 3}
    d.accept()
    for g, was in enumerate(before):
        changed = g in (1, 3) and max(was) > 1
        assert (p.output_rgb(g) != was) == changed
    win.undo()
    assert [p.output_rgb(g) for g in range(p.num_groups)] == before


def test_shift_all_and_cancel(win, qtbot):
    p = win.project
    win.show_color_shift()
    d = win.color_shift
    assert d is not None and d.badges.all_button.isChecked() and len(win._targets()) == p.num_groups
    d.strength.slider.setValue(100)                       # everything becomes the tint
    assert set(win.preview_colors.values()) == {(*d.tint, 255)}
    wait_idle(qtbot, win)
    assert win.viewport.panes["Original"].view.overlay.pixmap().isNull()     # all: nothing to dim
    assert rgb(shown(win, stripe(2))) == d.tint
    d.reject()
    wait_idle(qtbot, win)
    assert not win.preview_colors and not win.undo_stack
    assert rgb(shown(win, stripe(2))) == p.output_rgb(p.group_at_pixel(stripe(2), 3))


def test_shift_survives_edits_made_meanwhile(win):
    win.show_color_shift()
    d = win.color_shift
    assert d is not None
    d.strength.slider.setValue(50)
    win._merge([0, 1])
    assert len(d.badges.dots) == win.project.num_groups
    assert max(win.preview_colors) < win.project.num_groups
    click_pixel(win, stripe(4))                           # Original pixels pick the channel here
    assert win.selection.channels == [win.project.group_at_pixel(stripe(4), 3)]


# ------------------------------------------------------------- alpha ------

def test_alpha_panel(win, qtbot):
    p = win.project
    win.show_alpha_panel()
    panel = win.alpha_panel
    assert panel.isVisible()
    panel.strength.slider.setSliderDown(True)             # dragging: preview only
    panel.strength.slider.setValue(50)
    wait_idle(qtbot, win)
    assert shown(win, 3, "Original").alpha() == 50 and not p.alpha_edited
    panel.strength.slider.setSliderDown(False)
    assert {e.strength for e in p.alpha_edits} == {50} and len(win.undo_stack) == 1
    assert win.view_tools.alpha_button.text() == "Alpha edits*"
    panel.invert.click()
    wait_idle(qtbot, win)
    assert shown(win, 3).alpha() == round(155 * 0.5)      # in the other views as well
    coverage = p.total_counted
    win.view_tools.cutoff.slider.setValue(90)                    # the cutoff uses the edited alpha
    assert p.total_counted != coverage
    panel.reset_button.click()
    assert not p.alpha_edited and p.settings.alpha_threshold == 90
    win.undo()
    assert all(e.invert for e in p.alpha_edits) and panel.invert.isChecked()


# ------------------------------------------------------------ export ------

def test_export_dialog(win, tmp_path):
    win.project.settings.image_format = "tga"
    dlg = ExportDialog(win.project, str(tmp_path), win.prefs.export_files, parent=win)
    assert dlg.files() == {"mask"}                        # only the color map by default
    assert dlg.rle.isEnabled()
    dlg.fmt.setCurrentText("PNG")
    assert not dlg.rle.isEnabled()
    dlg.toggles["mask"].setChecked(False)
    assert not dlg.ok.isEnabled()                         # nothing to write
    dlg.toggles["colors_txt"].setChecked(True)
    assert dlg.ok.isEnabled() and not dlg.fmt.isEnabled()
    options = dlg.options()
    assert options["save_text"] and not options["save_mask"] and not options["save_project"]


def test_export_writes_only_what_is_ticked(win, qtbot, tmp_path, monkeypatch):
    out = tmp_path / "out"

    def use(dlg):
        dlg.folder.setText(str(out))
        dlg.toggles["reconstruction"].setChecked(True)
        return ExportDialog.DialogCode.Accepted
    monkeypatch.setattr(ExportDialog, "exec", use)
    win.export_dialog()
    wait_idle(qtbot, win)
    assert sorted(f.name for f in out.iterdir()) == ["image_mask.png", "image_reconstruction.png"]
    assert "Exported" in win.status.text()
    assert win.prefs.export_files == {"mask", "reconstruction"}              # remembered


def test_export_includes_an_open_color_shift(win, qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(ExportDialog, "exec", lambda dlg: ExportDialog.DialogCode.Rejected)
    win.show_color_shift()
    win.color_shift.strength.slider.setValue(100)
    win.export_dialog()
    assert win.project.output_rgb(0) == win.color_shift.tint


def test_copy_all_hex(win):
    win.copy_all_hex()
    lines = QGuiApplication.clipboard().text().splitlines()
    assert len(lines) == win.project.num_groups
    g = win.project.group_slot.index("R")
    assert lines[0] == f"RedColor\t{palette.rgb_to_hex(win.project.output_rgb(g))}"


# ----------------------------------------------------- project files ------

def test_save_and_load_project(win, tmp_path, monkeypatch, qtbot):
    path = tmp_path / "mine"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(path), ""))
    win._merge([0, 1])
    win.project.set_output_color(0, (9, 8, 7))
    assert win.is_unsaved()
    assert win.save_project()
    saved = tmp_path / "mine.cmap"
    assert saved.exists() and not win.is_unsaved()
    labels = win.project.labels.copy()
    win.auto_assign()
    wait_idle(qtbot, win)
    assert win.is_unsaved()
    win.load_project(saved)                               # its channels, as one edit
    assert np.array_equal(win.project.labels, labels) and win.project.output_rgb(0) == (9, 8, 7)
    assert not win.is_unsaved()                           # (it's the saved state again)
    win.undo()
    assert win.is_unsaved()
    win.redo()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: pytest.fail("asked again"))
    win._merge([0, 1])
    assert win.save_project()                             # Ctrl+S: same file, no question
    assert len(read_project(saved)["channels"]) == win.project.num_groups


def test_broken_project_file_changes_nothing(win, tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(main_window, "inform", lambda _w, _t, text: said.append(text))
    bad = tmp_path / "bad.cmproj.json"
    before = win.project.labels.copy()
    for content in ("not json", '{"groups": [{"slot": "R"}]}', '[]',
                    '{"settings": {"k": 99}, "groups": []}'):
        bad.write_text(content)
        win.load_project(bad)
    assert len(said) == 4 and np.array_equal(win.project.labels, before)
    assert win.project.settings.k == 8 and not win.undo_stack and win.project_path is None


def test_undoing_everything_counts_as_saved(win):
    assert not win.is_unsaved()
    win._merge([0, 1])
    win.undo()
    assert not win.is_unsaved()


def test_closing_with_unsaved_edits_asks(win, monkeypatch):
    answers = ["Cancel", "", "Save"]
    monkeypatch.setattr(main_window, "choose", lambda *_a: answers.pop(0))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: ("", ""))
    win._merge([0, 1])
    for _ in range(3):                                    # the last: Save, but no file picked
        win.close()
        assert win.isVisible()
    monkeypatch.setattr(main_window, "choose", lambda *_a: "Don't save")
    win.close()
    assert not win.isVisible()


def test_importing_another_image_asks_first(win, tmp_path, monkeypatch, qtbot):
    Image.new("RGB", (4, 4), (1, 2, 3)).save(tmp_path / "b.png")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(tmp_path / "b.png"), ""))
    monkeypatch.setattr(main_window, "choose", lambda *_a: "Cancel")
    win._merge([0, 1])
    win.open_image_dialog()
    assert not win.jobs.busy and win.project.width > 4
    monkeypatch.setattr(main_window, "choose", lambda *_a: "Don't save")
    win.open_image_dialog()
    qtbot.waitUntil(lambda: win.project.width == 4, timeout=10_000)
    assert not win.is_unsaved() and not win.undo_stack


# ------------------------------------------------------------ update ------

@pytest.mark.parametrize("problem", ["", "The download is damaged."])
def test_update_dialog(win, qtbot, tmp_path, monkeypatch, problem):
    from color_mapper import updater
    from color_mapper.ui.update_dialog import UpdateDialog
    exe, steps = tmp_path / "app.exe", []

    def download(info, target, progress):
        progress(10_000_000, 80_000_000)
        if problem:
            raise updater.UpdateError(problem)
        return tmp_path / "app.new.exe"
    monkeypatch.setattr(updater, "download", download)
    monkeypatch.setattr(updater, "test_run", lambda new, version: steps.append(("test", version)))
    monkeypatch.setattr(updater, "install", lambda new, target: steps.append(("install", target)))
    monkeypatch.setattr(updater, "start", lambda target: steps.append(("start", target)))
    d = UpdateDialog(updater.UpdateInfo("9.0.0", "", ""), exe, win)
    d.show()
    qtbot.waitUntil(lambda: not d.isVisible(), timeout=5000)
    assert d.error == problem and (d.result() == 1) == (not problem)
    assert steps == ([] if problem else [("test", "9.0.0"), ("install", exe), ("start", exe)])


def test_update_dialog_cancel(win, qtbot, tmp_path, monkeypatch):
    import time
    from color_mapper import updater
    from color_mapper.ui.update_dialog import UpdateDialog

    def download(info, target, progress):
        while progress(1, 2):
            time.sleep(0.01)
        raise updater.UpdateError("Cancelled.")
    monkeypatch.setattr(updater, "download", download)
    d = UpdateDialog(updater.UpdateInfo("9.0.0", "", ""), tmp_path / "app.exe", win)
    d.show()
    d.cancel_button.click()
    qtbot.waitUntil(lambda: not d.isVisible(), timeout=5000)
    assert d.error == "" and d.result() == 0


def test_running_from_source_offers_the_download_page(win, monkeypatch):
    from color_mapper.updater import UpdateInfo
    asked, opened = [], []
    monkeypatch.setattr(main_window, "choose", lambda _w, _t, text, _b: asked.append(text) or "Open page")
    monkeypatch.setattr(main_window.webbrowser, "open", opened.append)
    win.update_info = UpdateInfo("9.9.9", "https://example.invalid/r", "")
    win.on_update_clicked()
    assert "source code" in asked[0] and opened == ["https://example.invalid/r"]
