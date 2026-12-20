"""Tests for the details of the editor's look and feel: round slider handles,
centered letters, scrollbars on hover, size shortcuts, channel badges in menus,
and how a selection stands out.

What's checked here is mostly what's *drawn*, so the tests look at pixels.
"""

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QColor, QEnterEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSlider

from colormask_mapper import palette
from colormask_mapper.ui import theme
from colormask_mapper.ui import widgets as W
from colormask_mapper.ui.preferences import Prefs
from conftest import TWELVE, make_stripes

CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
KEYPAD = Qt.KeyboardModifier.KeypadModifier
NONE = Qt.KeyboardModifier.NoModifier


def pixels(image: QImage) -> np.ndarray:
    """(H, W, 4) R, G, B, A."""
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.width(), 4).copy()


def wait_idle(qtbot, w):
    runners = (w.jobs, w.renders, w.overlays, w.stats)
    for _ in range(2):
        qtbot.waitUntil(lambda: not any(r.busy for r in runners), timeout=20_000)
        qtbot.wait(20)


@pytest.fixture
def open_image(qtbot, tmp_path):
    def open_(image: Image.Image):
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
    return open_


@pytest.fixture
def win(open_image):
    return open_image(make_stripes(TWELVE))


# ------------------------------------------------------------------ drawing ------

@pytest.mark.parametrize("percent", range(60, 201, 10))
def test_slider_handles_are_round_at_every_size(qtbot, percent):
    m = theme.Metrics(ui_scale=percent / 100)
    s = QSlider(Qt.Orientation.Horizontal)
    qtbot.addWidget(s)
    s.setStyleSheet(theme.build_stylesheet(theme.DARK, m) +
                    "QSlider { background: #ffffff; } QSlider::groove:horizontal { background: #ffffff; }"
                    "QSlider::handle:horizontal { background: #000000; }")
    s.resize(200, m.slider_handle + 10)
    s.setValue(50)
    s.show()
    dark = pixels(s.grab().toImage())[..., 0] < 128
    ys, xs = np.nonzero(dark)
    box = dark[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    assert abs(box.shape[0] - box.shape[1]) <= 1
    assert not (box[0, 0] or box[0, -1] or box[-1, 0] or box[-1, -1])
    assert 0.70 < box.mean() < 0.90                   # a circle fills 79% of its square


@pytest.mark.parametrize("letter", palette.SLOT_KEYS)
@pytest.mark.parametrize("size", [22, 31, 34, 48])
def test_badge_letters_are_centered(qtbot, letter, size):
    dot = W.ColorDot("#000000", size, letter, "#ffffff", font_family=theme.FONT_LETTER)
    qtbot.addWidget(dot)
    dot.setStyleSheet("background: #000000;")
    ink = pixels(dot.grab().toImage())[..., 0] > 100
    inner = np.zeros_like(ink)
    inner[3:-3, 3:-3] = True                          # (not the edge of the circle)
    ys, xs = np.nonzero(ink & inner)
    assert abs((xs.min() + xs.max()) / 2 - (size - 1) / 2) <= 1
    assert abs((ys.min() + ys.max()) / 2 - (size - 1) / 2) <= 1


# --------------------------------------------------------------- scrollbars ------

def hover(widget, on: bool) -> None:
    here = QPointF(5, 5)
    QApplication.sendEvent(widget, QEnterEvent(here, here, here) if on else QEvent(QEvent.Type.Leave))


def test_scrollbars_show_on_hover_only(open_image, qtbot):
    rng = np.random.default_rng(1)
    w = open_image(Image.fromarray(rng.integers(60, 190, (60, 80, 3), dtype=np.uint8)))
    card = w.channels.rows[0][0]
    w._on_channel_clicked(0, NONE)
    assert card.property("card") == "selected" and not card.tray.bar.isVisible()
    hover(card, True)
    assert card.tray.bar.isVisible()
    hover(card, False)
    assert not card.tray.bar.isVisible()
    bar = w.channels.verticalScrollBar()
    assert bar.maximum() > 0 and bar.property("shown") is False
    width = w.channels.viewport().width()
    hover(w.channels, True)
    assert bar.property("shown") is True
    assert w.channels.viewport().width() == width     # nothing moves
    bar.setSliderDown(True)
    hover(w.channels, False)
    assert bar.property("shown") is True              # while it's being dragged


# ---------------------------------------------------------------- shortcuts ------

@pytest.mark.parametrize("key, mods, ui, text", [
    (Qt.Key.Key_Equal, CTRL, 110, 100),               # US keyboard: Ctrl and the = key
    (Qt.Key.Key_Plus, CTRL, 110, 100),                # a keyboard with its own + key
    (Qt.Key.Key_Plus, CTRL | KEYPAD, 110, 100),
    (Qt.Key.Key_Minus, CTRL, 90, 100),
    (Qt.Key.Key_Plus, CTRL | SHIFT, 100, 110),        # US: Shift and = arrives as +
    (Qt.Key.Key_Plus, CTRL | SHIFT | KEYPAD, 100, 110),
    (Qt.Key.Key_Underscore, CTRL | SHIFT, 100, 90),   # US: Shift and - arrives as _
    (Qt.Key.Key_Minus, CTRL | SHIFT, 100, 90),
    (Qt.Key.Key_Plus, NONE, 100, 100),
])
def test_size_shortcuts(win, key, mods, ui, text):
    QTest.keyClick(win, key, mods)
    assert (win.prefs.ui_percent, win.prefs.font_percent) == (ui, text)


def test_size_shortcuts_stop_at_the_limits(win):
    for _ in range(12):
        QTest.keyClick(win, Qt.Key.Key_Equal, CTRL)
    assert win.prefs.ui_percent == 200
    for _ in range(16):
        QTest.keyClick(win, Qt.Key.Key_Minus, CTRL)
    assert win.prefs.ui_percent == 60


def test_size_shortcuts_work_from_the_color_window(win):
    win.show_color_list(0)
    QTest.keyClick(win.color_list.search, Qt.Key.Key_Equal, CTRL)
    assert win.prefs.ui_percent == 110 and win.color_list.search.text() == ""


# ------------------------------------------------------------ channel menus ------

def test_every_channel_menu_shows_the_badges(win, monkeypatch):
    p, menus = win.project, []

    def keep(menu, *_args):
        menus.append([(a.text(), a.icon()) for a in menu.actions() if a.isEnabled()
                      and not a.isSeparator()])
    monkeypatch.setattr(W.RoundMenu, "show_below", keep)
    monkeypatch.setattr(W.RoundMenu, "exec", keep)
    card = win.channels.rows[0][0]
    win._on_colors_clicked(np.array([0]), NONE)
    QTest.mouseClick(card.swatches[0][0], Qt.MouseButton.RightButton)
    win.viewport.selection_bar.move_button.click()
    win._color_menu_at(np.array([0]), QPoint(0, 0))
    card.merge.click()
    QTest.mouseClick(card.badge, Qt.MouseButton.LeftButton)
    assert len(menus) == 5
    from colormask_mapper.ui.channel_panel import BADGE
    for entries in menus:
        assert len(entries) >= p.num_groups - 1
        for text, icon in entries:
            assert not icon.isNull(), text
            slot = next((s for s in palette.SLOT_KEYS if palette.SLOT_NAMES[s] in text.split()), None)
            if slot is not None:                      # the badge's color, left of the letter
                image = icon.pixmap(44, 44).toImage()
                got = image.pixelColor(round(image.width() * 0.08), image.height() // 2)
                want = QColor(BADGE[slot])
                assert max(abs(got.red() - want.red()), abs(got.green() - want.green()),
                           abs(got.blue() - want.blue())) < 25, text


# ------------------------------------------------------------- highlighting ------

def shown(win, view: str) -> np.ndarray:
    """What a view shows, at one pixel per image pixel."""
    v = win.viewport.panes[view].view
    image = QImage(v.item.pixmap().size(), QImage.Format.Format_RGBA8888)
    image.fill(QColor("#3a3a3a"))                     # (instead of the checkerboard)
    from PySide6.QtGui import QPainter
    p = QPainter(image)
    p.drawPixmap(0, 0, v.item.pixmap())
    p.drawPixmap(0, 0, v.overlay.pixmap())
    p.end()
    return pixels(image)[..., :3].astype(int)


def show_views(win, qtbot, *names):
    for name in names:
        win.tab_buttons[name].setChecked(True)
    wait_idle(qtbot, win)


@pytest.mark.parametrize("slots", ["K", "KW"])
def test_black_stands_out(win, qtbot, slots):
    show_views(win, qtbot, "Color Map")
    p = win.project
    picked = [p.group_slot.index(s) for s in slots]
    for g in picked:
        win._on_channel_clicked(g, SHIFT)
    wait_idle(qtbot, win)
    row, labels = shown(win, "Color Map")[3], p.labels[p.inverse[:p.width]]
    for g in picked:
        lit = row[labels == g][0]
        assert tuple(lit) == palette.SLOT_RGB[p.group_slot[g]]        # its real color
        others = row[~np.isin(labels, picked)]
        assert np.abs(others - lit).max(axis=1).min() > 80            # unlike all the others


def test_bright_selections_still_fade_to_black(win, qtbot):
    show_views(win, qtbot, "Color Map")
    p = win.project
    g = p.group_slot.index("Y")
    win._on_channel_clicked(g, NONE)
    wait_idle(qtbot, win)
    row, labels = shown(win, "Color Map")[3], p.labels[p.inverse[:p.width]]
    assert row[labels != g].max() <= 80


def test_selected_transparent_pixels_show_solid(open_image, qtbot):
    alpha = np.full((10, 72), 60, dtype=np.uint8)
    alpha[5:] = 0                                     # the lower half is invisible
    win = open_image(make_stripes(TWELVE, alpha=alpha))
    show_views(win, qtbot, "Color Map", "Reconstruction")
    p = win.project
    ci = p.color_at_pixel(3, 3)                       # the first red stripe
    win._on_colors_clicked(np.array([ci]), NONE)
    wait_idle(qtbot, win)
    g = int(p.labels[ci])
    want = {"Original": TWELVE[0], "Color Map": palette.SLOT_RGB[p.group_slot[g]],
            "Reconstruction": p.output_rgb(g)}
    for view, color in want.items():
        assert tuple(shown(win, view)[3, 3]) == color, view
        assert tuple(shown(win, view)[8, 3]) == (0x3a, 0x3a, 0x3a), view      # still invisible
    win.clear_selection()
    assert tuple(shown(win, "Original")[3, 3]) != TWELVE[0]
