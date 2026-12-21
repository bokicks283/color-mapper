"""Tests for what changed for 1.0: the new name, ..."""

import pytest
from PySide6.QtCore import QSettings

from color_mapper import APP_NAME, updater
from test_ui_round3 import open_image  # noqa: F401
from color_mapper.ui.preferences import take_over_old


def ini(tmp_path, name: str) -> QSettings:
    return QSettings(str(tmp_path / f"{name}.ini"), QSettings.Format.IniFormat)


# ------------------------------------------------------------- the name ------

def test_the_name():
    assert APP_NAME == "Color Mapper"
    assert updater.EXE_NAME == "ColorMapper.exe"
    assert updater.OLD_EXE_NAME == "ColorMaskMapper.exe"


def test_preferences_of_colormask_mapper_are_taken_over(tmp_path):
    old, new = ini(tmp_path, "old"), ini(tmp_path, "new")
    old.setValue("theme", "light")
    old.setValue("ui_percent", 120)
    assert take_over_old(new, old)
    assert new.value("theme") == "light" and int(str(new.value("ui_percent"))) == 120
    assert old.value("theme") == "light"                     # 0.x copies keep theirs
    old.setValue("theme", "dark")
    assert not take_over_old(new, old)                       # only once
    assert new.value("theme") == "light"


def test_nothing_to_take_over(tmp_path):
    new = ini(tmp_path, "new")
    assert not take_over_old(new, ini(tmp_path, "old")) and not new.allKeys()


def test_release_uploads_both_names():
    from pathlib import Path
    script = (Path(__file__).parents[1] / "scripts" / "release.ps1").read_text()
    assert "ColorMaskMapper.exe" in script and "$assets" in script


# ------------------------------------------------------------- the icon ------

def test_icon_has_every_size():
    from PIL import Image
    from color_mapper.ui.app import ICON
    with Image.open(ICON) as ico:
        assert {16, 24, 32, 48, 256} <= {w for w, _h in ico.info["sizes"]}
    assert (ICON.parent / "app.png").exists()


def test_icon_in_the_window_and_title_bar(qtbot, tmp_path):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication
    from color_mapper.ui.main_window import MainWindow
    from color_mapper.ui.preferences import Prefs
    from color_mapper.ui.titlebar import HTCAPTION
    w = MainWindow(Prefs(ini(tmp_path, "p")), check_updates=False)
    qtbot.addWidget(w)
    w.show()
    assert not QApplication.windowIcon().isNull() and not w.windowIcon().isNull()
    bar = w.title_bar
    assert not bar.icon.pixmap().isNull()
    middle = bar.icon.mapTo(w, bar.icon.rect().center())
    assert bar.zone_at(QPoint(middle)) == HTCAPTION              # the window drags by it


# ------------------------------------------------------------- errors ------

def raising_hook(tmp_path, parent=None):
    from color_mapper.ui.errors import ErrorHook
    hook = ErrorHook(lambda: parent, tmp_path)
    told = []
    hook.tell = lambda short, details, path: told.append((short, details, path))   # type: ignore[method-assign]
    return hook, told


def error_info(message: str):
    try:
        raise RuntimeError(message)
    except RuntimeError as exc:
        return type(exc), exc, exc.__traceback__


def test_errors_go_into_the_log(tmp_path):
    hook, told = raising_hook(tmp_path)
    hook.handle(*error_info("first"))
    (short, details, path), = told
    assert short == "RuntimeError: first" and "Traceback" in details
    assert path == tmp_path / "error.log"
    text = path.read_text(encoding="utf-8")
    assert "Color Mapper" in text and "RuntimeError: first" in text and "error_info" in text


def test_a_second_error_only_goes_into_the_log(tmp_path):
    hook, told = raising_hook(tmp_path)

    def tell(short, details, path):
        told.append(short)
        hook.handle(*error_info("while the message is open"))
    hook.tell = tell                                              # type: ignore[method-assign]
    hook.handle(*error_info("first"))
    assert told == ["RuntimeError: first"]
    assert "while the message is open" in (tmp_path / "error.log").read_text(encoding="utf-8")
    hook.handle(*error_info("later"))                             # once closed, shown again
    assert len(told) == 2


def test_the_log_keeps_the_newest(tmp_path):
    from color_mapper.ui import errors
    for i in range(400):
        errors.log_error(f"entry {i}\n" + "x" * 2000, tmp_path)
    text = (tmp_path / "error.log").read_text(encoding="utf-8")
    assert len(text) <= errors.LOG_LIMIT and text.startswith("=== ")
    assert "entry 399" in text and "entry 0\n" not in text


@pytest.mark.qt_no_exception_capture
def test_errors_in_qt_callbacks_reach_the_hook(qtbot, tmp_path, monkeypatch):
    """A click that fails must not vanish (Qt calls the hook for it)."""
    import sys
    from PySide6.QtWidgets import QPushButton
    hook, told = raising_hook(tmp_path)
    monkeypatch.setattr(sys, "excepthook", hook.handle)
    button = QPushButton()
    qtbot.addWidget(button)

    def fail():
        raise ValueError("in a click")
    button.clicked.connect(fail)
    button.click()
    assert told and told[0][0] == "ValueError: in a click"


def test_failed_jobs_are_logged(qtbot, tmp_path, monkeypatch):
    import os
    from pathlib import Path
    from color_mapper.ui import main_window
    from color_mapper.ui.main_window import MainWindow
    from color_mapper.ui.preferences import Prefs
    monkeypatch.setattr(main_window, "inform", lambda *_a: None)
    w = MainWindow(Prefs(ini(tmp_path, "p")), check_updates=False)
    qtbot.addWidget(w)
    w.open_image(tmp_path / "missing.png")
    qtbot.waitUntil(lambda: not w.jobs.busy, timeout=10_000)
    log = Path(os.environ["LOCALAPPDATA"]) / "ColorMapper" / "error.log"
    assert "Opening missing.png failed" in log.read_text(encoding="utf-8")


# ----------------------------------------------------- color window bar ------

@pytest.mark.parametrize("look", ["dark", "light"])
def test_color_window_scrollbar_has_a_track(open_image, qtbot, look):
    import numpy as np
    from PIL import Image
    from color_mapper.ui import theme
    from test_ui_round3 import pixels
    noise = np.random.default_rng(1).integers(0, 256, (60, 60, 3), dtype=np.uint8)
    w = open_image(Image.fromarray(noise))
    w.prefs.theme = look
    w.apply_preferences()
    w.show_color_list(-1)
    bar = w.color_list.grid.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.isVisible() and bar.maximum() > 0, timeout=5000)
    assert not bar.underMouse()                                  # visible without hovering
    pal = theme.current()[0]
    image = pixels(bar.grab().toImage())
    colors = {tuple(int(c) for c in px[:3]) for px in image.reshape(-1, 4) if px[3] == 255}

    def has(hex_color):
        q = tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
        return any(sum(abs(a - b) for a, b in zip(c, q)) < 12 for c in colors)
    assert has(pal.panel) and has(pal.scroll)                    # the track, and the handle in it
    w.color_list.hide()


@pytest.mark.parametrize("percent", range(60, 201, 10))
def test_scrollbar_radii_fit_at_every_ui_size(percent):
    """Qt draws square corners when a radius is more than half the width."""
    from color_mapper.ui.theme import Metrics, scroll_sizes
    s = scroll_sizes(Metrics(ui_scale=percent / 100))
    assert 2 * s.bar_radius <= s.bar and 2 * s.flat_radius <= s.flat
    assert 2 * s.track_radius <= s.track - s.gap
    assert s.handle == s.track - s.gap - 2 * s.handle_margin
    assert 2 * s.handle_radius <= s.handle and s.handle_radius >= 1


@pytest.mark.parametrize("percent", [100, 120, 140])
def test_color_window_scrollbar_is_round(open_image, qtbot, percent):
    """The corners of the track and of its handle aren't painted."""
    import numpy as np
    from PIL import Image
    from color_mapper.ui import theme
    from test_ui_round3 import pixels
    noise = np.random.default_rng(1).integers(0, 256, (60, 60, 3), dtype=np.uint8)
    w = open_image(Image.fromarray(noise))
    w.prefs.ui_percent = percent
    w.apply_preferences()
    w.show_color_list(-1)
    bar = w.color_list.grid.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.isVisible() and bar.maximum() > 0, timeout=5000)
    pal = theme.current()[0]
    # The window, cut to the bar: grabbing the bar alone would fill what's
    # around its rounded corners with the panel color.
    rect = bar.rect().translated(bar.mapTo(w.color_list, bar.rect().topLeft()))
    image = pixels(w.color_list.grab(rect).toImage()).astype(int)

    def where(hex_color):
        q = np.array([int(hex_color[i:i + 2], 16) for i in (1, 3, 5)])
        return (np.abs(image[..., :3] - q).sum(axis=2) < 12) & (image[..., 3] == 255)

    def corner_is_empty(mask):
        ys, xs = np.nonzero(mask)
        assert len(ys), "not painted at all"
        return not mask[ys.min(), xs.min()]
    handle = where(pal.scroll)
    track = where(pal.panel) | handle
    assert corner_is_empty(handle), f"square handle at {percent}%"
    assert corner_is_empty(track), f"square track at {percent}%"
    w.color_list.hide()
