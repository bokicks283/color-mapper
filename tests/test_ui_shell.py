"""Tests for the Qt editor's foundation: theme, preferences, window shell, console fix.

Qt tests run "offscreen" (no window appears; see conftest.py) and use the
``qtbot`` fixture from pytest-qt, which keeps widgets alive for the test and
can click them or wait for signals.
"""

import sys

import pytest
from PySide6.QtCore import QSettings

from colormask_mapper import __main__ as entry
from colormask_mapper.core import ColorMaskProject, Settings
from colormask_mapper.ui import theme
from colormask_mapper.ui.app import load_fonts, make_app
from colormask_mapper.ui.preferences import Prefs
from conftest import TWELVE, make_stripes


@pytest.fixture(autouse=True, scope="module")
def app():
    """Create the QApplication our way (fonts loaded) before pytest-qt does."""
    return make_app()


@pytest.fixture
def prefs(tmp_path):
    """Preferences in a temporary .ini file, never the real registry."""
    return Prefs(QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat))


@pytest.fixture
def window(qtbot, prefs):
    from colormask_mapper.ui.main_window import MainWindow
    w = MainWindow(prefs, check_updates=False)
    qtbot.addWidget(w)
    return w


def test_bundled_fonts_load():
    families = load_fonts()
    assert "Roboto" in families and "Reem Kufi" in families


def test_stylesheet_builds_for_both_themes_and_scales():
    small = theme.build_stylesheet(theme.LIGHT, theme.Metrics(0.8, 0.8))
    big = theme.build_stylesheet(theme.DARK, theme.Metrics(1.5, 1.2))
    assert 'QPushButton[pill="dark"]' in small and theme.DARK.window in big
    assert theme.Metrics(2.0).px(10) == 20
    assert theme.Metrics(0.1, 0.1).pt(13) == 9          # fonts never get unreadable


def test_prefs_defaults_and_bad_values(prefs):
    assert (prefs.theme, prefs.font_percent, prefs.ui_percent, prefs.export_format) == \
        ("dark", 100, 100, "png")
    prefs.store.setValue("theme", "purple")
    prefs.store.setValue("font_percent", "huge")
    prefs.store.setValue("ui_percent", 9999)
    prefs.store.setValue("export_format", "jpg")
    assert (prefs.theme, prefs.font_percent, prefs.ui_percent, prefs.export_format) == \
        ("dark", 100, 200, "png")


def test_prefs_round_trip(tmp_path):
    path = str(tmp_path / "p.ini")
    a = Prefs(QSettings(path, QSettings.Format.IniFormat))
    a.theme, a.font_percent, a.export_format = "light", 130, "tga"
    a.store.sync()
    b = Prefs(QSettings(path, QSettings.Format.IniFormat))
    assert (b.theme, b.font_percent, b.export_format) == ("light", 130, "tga")
    assert b.metrics().font_scale == pytest.approx(1.3)


def test_window_shell(window):
    assert [b.text() for b in window.tab_buttons.values()] == \
        ["Original", "Color Map", "Reconstruction", "Alpha"]
    assert "Import an image" in window.status.text()


def test_last_tab_cannot_be_switched_off(window):
    tabs = window.tab_buttons
    for b in tabs.values():
        b.setChecked(False)
    assert sum(b.isChecked() for b in tabs.values()) == 1


def test_preferences_apply_live(window, prefs, app):
    before = app.styleSheet()
    prefs.theme = "light"
    window.apply_preferences()
    assert app.styleSheet() != before and theme.LIGHT.window in app.styleSheet()


def test_open_image_shows_fidelity(window, tmp_path, prefs, qtbot):
    prefs.export_format = "tga"
    path = tmp_path / "crate.png"
    make_stripes(TWELVE).save(path)
    window.open_image(path)                      # runs on a worker thread
    qtbot.waitUntil(lambda: window.project is not None and not window.jobs.busy, timeout=10_000)
    assert window.project is not None
    assert window.project.settings.image_format == "tga"   # preference default used
    assert "detail kept" in window.status.text()


def test_update_found_highlights_the_update_pill(window):
    from colormask_mapper.updater import UpdateInfo
    window._on_update_result((UpdateInfo("9.9.9", "https://example.invalid", ""), True))
    assert window.update_pill.property("attention") is True


# ---------------------------------------------------------------------------
# Console fix (__main__.py)
# ---------------------------------------------------------------------------

def test_attach_does_nothing_when_output_exists(monkeypatch):
    called = []
    monkeypatch.setattr(entry, "_ancestor_pids", lambda limit: called.append(limit) or [])
    entry._attach_parent_console()           # pytest's stdout exists
    assert called == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process list")
def test_ancestor_pids_finds_our_parent():
    import os
    chain = entry._ancestor_pids(limit=3)
    assert chain and chain[0] == os.getppid()


# ---------------------------------------------------------------------------
# Custom title bar (the Windows messages themselves need a real desktop)
# ---------------------------------------------------------------------------

def test_edge_zones():
    from colormask_mapper.ui import titlebar as T
    def at(x, y):
        return T.edge_zone(x, y, 800, 600, 8)
    assert (at(0, 0), at(799, 0), at(0, 599), at(799, 599)) == (
        T.HTTOPLEFT, T.HTTOPRIGHT, T.HTBOTTOMLEFT, T.HTBOTTOMRIGHT)
    assert (at(400, 3), at(400, 595), at(3, 300), at(795, 300)) == (
        T.HTTOP, T.HTBOTTOM, T.HTLEFT, T.HTRIGHT)
    assert at(400, 300) is None and at(8, 8) is None


def test_title_bar_zones(window, qtbot):
    from colormask_mapper.ui import titlebar as T
    bar = window.title_bar
    for b in bar.buttons:
        b.show()                      # hidden offscreen, where the system frame is used
    window.show()
    qtbot.wait(20)
    def at(widget):
        return bar.zone_at(widget.mapTo(window, widget.rect().center()))
    assert at(bar.max_button) == T.HTMAXBUTTON
    assert at(bar.close_button) == at(bar.min_button) == at(window.file_pill) == T.HTCLIENT
    assert at(bar) == T.HTCAPTION                      # the empty middle drags the window
    assert at(window.viewport) == T.HTCLIENT


def test_window_buttons_work(window, qtbot):
    bar = window.title_bar
    window.show()
    bar.max_button.click()
    assert window.isMaximized()
    bar.sync_state()
    assert bar.max_button.kind == "restore"
    bar.max_button.click()
    assert not window.isMaximized()
    bar.min_button.click()
    assert window.isMinimized()
    window.showNormal()
    bar.close_button.click()
    assert not window.isVisible()


# ---------------------------------------------------------------------------
# Menus, dropdowns and our own dialog windows
# ---------------------------------------------------------------------------

def corner_is_clear(widget):
    """The widget's very corner is see-through, i.e. it's really rounded."""
    return widget.grab().toImage().pixelColor(0, 0).alpha() == 0


def test_menus_have_rounded_corners_on_every_side(window):
    menu = window.file_pill.menu()
    menu.resize(menu.sizeHint())
    assert corner_is_clear(menu)
    assert menu.windowFlags() & menu.windowFlags().FramelessWindowHint


def test_dropdown_keeps_and_reports_its_choice(qtbot):
    from colormask_mapper.ui.widgets import PillSelect
    box = PillSelect(["PNG", "TGA"], "TGA")
    qtbot.addWidget(box)
    seen = []
    box.currentTextChanged.connect(seen.append)
    box.setCurrentText("nope")                  # ignored
    box.setCurrentText("PNG")
    box.setCurrentText("PNG")                   # no change, no signal
    assert (box.currentText(), box.currentIndex(), seen) == ("PNG", 0, ["PNG"])


def test_every_dialog_uses_our_frame(window, prefs, qtbot):
    from colormask_mapper.ui.dialogs import AppDialog, ExportDialog, MessageDialog
    from colormask_mapper.ui.preferences import PreferencesDialog
    project = ColorMaskProject(make_stripes(TWELVE), Settings())
    for dlg in (ExportDialog(project, "x", {"mask"}, parent=window), MessageDialog("Hi", "Text", ["OK"], window),
                PreferencesDialog(prefs, window.apply_preferences, window)):
        assert isinstance(dlg, AppDialog)
        dlg.show()
        assert corner_is_clear(dlg)
        dlg.bar.close_button.click()
        assert not dlg.isVisible()


def test_message_reports_the_button_picked(window):
    from PySide6.QtWidgets import QPushButton
    from colormask_mapper.ui.dialogs import MessageDialog
    dlg = MessageDialog("Save?", "Save first?", ["Cancel", "Don't save", "Save"], window)
    buttons = {b.text(): b for b in dlg.findChildren(QPushButton)}
    buttons["Don't save"].click()
    assert dlg.choice == "Don't save"


def test_preferences_cancel_restores(window, prefs):
    from colormask_mapper.ui.preferences import PreferencesDialog
    dlg = PreferencesDialog(prefs, window.apply_preferences, window)
    dlg.theme_box.setCurrentText("Light")
    dlg.font_box.plus.click()
    assert (prefs.theme, prefs.font_percent) == ("light", 110)
    dlg.reject()
    assert (prefs.theme, prefs.font_percent) == ("dark", 100)
