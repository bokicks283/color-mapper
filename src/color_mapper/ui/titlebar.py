"""titlebar.py - the window's own title bar, replacing the one Windows draws.

How a custom title bar works on Windows
---------------------------------------
Windows splits a window into the *client area* (ours to draw) and the
*non-client area* (title bar and borders, drawn by Windows). Simply asking
Qt for a "frameless" window removes the second part, but also everything that
comes with it: edge resizing, snapping, the shadow, the minimize animation.

So the window keeps its normal frame *style*, and we answer two of the
messages Windows sends to every window:

- ``WM_NCCALCSIZE`` "how big is your client area?"
  We answer "the whole window", which leaves no room for a drawn title bar.
- ``WM_NCHITTEST`` "what is at this mouse position?"
  We answer "a resize edge", "the title bar" (Windows then handles dragging,
  snapping and double-click to maximize), "the maximize button" (Windows 11
  then shows its snap-layout menu) or "ordinary content".

Everything here that talks to Windows is in :class:`NativeFrame`. On other
systems, and in the offscreen tests, it's not used and the window keeps its
ordinary frame; our bar then hides its minimize/maximize/close buttons.
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QWidget

from . import widgets as W
from .theme import Metrics, Palette

# Answers to WM_NCHITTEST (names and values from the Windows headers).
HTCLIENT, HTCAPTION, HTMAXBUTTON = 1, 2, 9
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT = 10, 11, 12, 13, 14
HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 15, 16, 17


def edge_zone(x: int, y: int, width: int, height: int, border: int) -> int | None:
    """Which resize edge or corner (x, y) is on, or None if it's inside."""
    left, right = x < border, x >= width - border
    if y < border:
        return HTTOPLEFT if left else HTTOPRIGHT if right else HTTOP
    if y >= height - border:
        return HTBOTTOMLEFT if left else HTBOTTOMRIGHT if right else HTBOTTOM
    return HTLEFT if left else HTRIGHT if right else None


class WindowButton(QAbstractButton):
    """A round minimize / maximize / close button. The circle is small, but
    the whole widget around it is clickable."""

    def __init__(self, kind: str, tooltip: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.kind = kind                        # "min", "max", "restore" or "close"
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._circle, self._dark, self._light = 20, QColor("#202020"), QColor("#d9d9d9")
        self.native_hover = False               # set by NativeFrame (maximize only)

    def set_look(self, m: Metrics, pal: Palette) -> None:
        self._circle = m.px(20)
        self._dark, self._light = QColor(pal.button), QColor(pal.button_text)
        self.setFixedSize(m.px(28), m.px(32))
        self.update()

    def sizeHint(self) -> QSize:
        return self.size()

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        hot = self.underMouse() or self.native_hover or self.isDown()
        back, ink = (QColor("#ffffff"), self._dark) if hot else (self._dark, self._light)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        d = self._circle
        p.translate((self.width() - d) / 2, (self.height() - d) / 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(back)
        p.drawEllipse(QRectF(0, 0, d, d))
        pen = QPen(ink, max(1.2, d * 0.08))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        a, b = d * 0.34, d * 0.66               # the symbol's near and far edge
        if self.kind == "min":
            p.drawLine(QPointF(a, d * 0.5), QPointF(b, d * 0.5))
        elif self.kind == "max":
            p.drawRect(QRectF(a, a, b - a, b - a))
        elif self.kind == "restore":            # two overlapping windows
            s = (b - a) * 0.72
            p.drawRect(QRectF(a, b - s, s, s))
            p.drawPolyline([QPointF(b - s, b - s), QPointF(b - s, a), QPointF(b, a),
                            QPointF(b, a + s), QPointF(a + s, a + s)])
        else:
            p.drawLine(QPointF(a, a), QPointF(b, b))
            p.drawLine(QPointF(a, b), QPointF(b, a))
        p.end()


class TitleBar(QFrame):
    """The strip along the top: menus on the left, window buttons on the
    right. The free space between them drags the window."""

    def __init__(self, window: QWidget, menus: list[QWidget]):
        super().__init__(window)
        self._window = window
        self.setProperty("bar", "title")
        self.row = QHBoxLayout(self)
        # The app's icon, before the menus. It lets clicks through, so the
        # window can be dragged by it like by the rest of the bar.
        self.icon = QLabel()
        self.icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.row.addWidget(self.icon)
        for w in menus:
            self.row.addWidget(w)
        self.row.addStretch(1)
        self.min_button = WindowButton("min", "Minimize")
        self.max_button = WindowButton("max", "Maximize")
        self.close_button = WindowButton("close", "Close")
        self.buttons = (self.min_button, self.max_button, self.close_button)
        for b in self.buttons:
            self.row.addWidget(b)
        self.min_button.clicked.connect(window.showMinimized)
        self.max_button.clicked.connect(self.toggle_maximized)
        self.close_button.clicked.connect(window.close)

    def apply_theme(self, m: Metrics, pal: Palette) -> None:
        self.setFixedHeight(m.title_h)
        self.row.setContentsMargins(m.px(14), 0, m.px(16), 0)
        self.row.setSpacing(m.px(2))
        size = m.px(22)
        self.icon.setPixmap(QApplication.windowIcon().pixmap(QSize(size, size), self.devicePixelRatioF()))
        self.icon.setContentsMargins(0, 0, m.px(8), 0)
        for b in self.buttons:
            b.set_look(m, pal)
        W.add_shadow(self, m, pal.shadow, dx=0)
        self.raise_()                           # its shadow falls on what's below

    def toggle_maximized(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()

    def sync_state(self) -> None:
        """Show the right symbol after the window was maximized or restored."""
        big = self._window.isMaximized()
        self.max_button.kind = "restore" if big else "max"
        self.max_button.setToolTip("Restore" if big else "Maximize")
        self.max_button.update()

    def zone_at(self, pos: QPoint) -> int:
        """What's at ``pos`` (window coordinates), as a WM_NCHITTEST answer."""
        here = self.mapFrom(self._window, pos)
        if not self.rect().contains(here):
            return HTCLIENT
        child = self.childAt(here)
        if child is self.max_button:
            return HTMAXBUTTON
        return HTCAPTION if child is None else HTCLIENT


class NativeFrame:
    """The Windows side of the custom title bar, for one window.

    Create it before the window is first shown, and pass every
    ``nativeEvent`` of the window to :meth:`handle`.
    """

    WM_NCCALCSIZE, WM_NCHITTEST = 0x0083, 0x0084
    WM_NCLBUTTONDOWN, WM_NCLBUTTONUP, WM_NCLBUTTONDBLCLK = 0x00A1, 0x00A2, 0x00A3

    def __init__(self, window: QWidget, bar: TitleBar):
        self._window, self._bar = window, bar
        self._user32 = u = ctypes.WinDLL("user32")
        # ctypes assumes 32-bit ints unless told otherwise; window handles and
        # styles are 64-bit, so declare the ones we use.
        u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
        u.IsZoomed.argtypes = [wintypes.HWND]
        u.GetDpiForWindow.argtypes = [wintypes.HWND]
        u.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]

        # "Frameless" tells Qt not to reserve space for borders...
        window.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.hwnd = int(window.winId())
        # ...and then we give the window its normal Windows style back.
        caption, thick_frame, sys_menu, min_box, max_box = (
            0x00C00000, 0x00040000, 0x00080000, 0x00020000, 0x00010000)
        gwl_style = -16
        style = u.GetWindowLongPtrW(self.hwnd, gwl_style)
        u.SetWindowLongPtrW(self.hwnd, gwl_style,
                            style | caption | thick_frame | sys_menu | min_box | max_box)
        # Let the compositor (DWM) draw the normal window shadow.
        margins = (ctypes.c_int * 4)(0, 0, 0, 1)
        dwm = ctypes.WinDLL("dwmapi")
        dwm.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.c_void_p]
        dwm.DwmExtendFrameIntoClientArea(self.hwnd, margins)
        # NOSIZE | NOMOVE | NOZORDER | NOACTIVATE | FRAMECHANGED: "recalculate the frame".
        u.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)

        # While Windows owns the maximize button, Qt sees no mouse there, so
        # this checks when the mouse has left it.
        self._hover_timer = QTimer(window)
        self._hover_timer.setInterval(80)
        self._hover_timer.timeout.connect(self._check_hover)

    def _border(self) -> tuple[int, int]:
        """Width and height of the (invisible) resize border, in pixels."""
        u = self._user32
        dpi = u.GetDpiForWindow(self.hwnd) or 96
        padded = u.GetSystemMetricsForDpi(92, dpi)            # SM_CXPADDEDBORDER
        return (u.GetSystemMetricsForDpi(32, dpi) + padded,   # SM_CXSIZEFRAME
                u.GetSystemMetricsForDpi(33, dpi) + padded)   # SM_CYSIZEFRAME

    @staticmethod
    def _taskbar_autohides() -> bool:
        class AppBarData(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                        ("uCallbackMessage", wintypes.UINT), ("uEdge", wintypes.UINT),
                        ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]
        data = AppBarData()
        data.cbSize = ctypes.sizeof(data)
        shell = ctypes.WinDLL("shell32")
        return bool(shell.SHAppBarMessage(4, ctypes.byref(data)) & 1)   # ABM_GETSTATE, ABS_AUTOHIDE

    def handle(self, message: int) -> tuple[bool, int] | None:
        """Answer one Windows message: ``(True, answer)``, or None to let Qt
        and Windows handle it as usual."""
        msg = wintypes.MSG.from_address(message)
        if msg.message == self.WM_NCCALCSIZE and msg.wParam:
            self._calc_size(msg.lParam)
            return True, 0
        if msg.message == self.WM_NCHITTEST:
            # The position is packed into one number as two signed 16-bit values.
            x = ctypes.c_short(msg.lParam & 0xFFFF).value
            y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
            return True, self._hit_test(x, y)
        if msg.wParam == HTMAXBUTTON and msg.message in (self.WM_NCLBUTTONDOWN,
                                                         self.WM_NCLBUTTONDBLCLK):
            return True, 0                      # or Windows draws its own old button here
        if msg.wParam == HTMAXBUTTON and msg.message == self.WM_NCLBUTTONUP:
            self._bar.toggle_maximized()
            return True, 0
        return None

    def _calc_size(self, lparam: int) -> None:
        """Make the client area the whole window (``lparam`` points to its rectangle)."""
        if not self._user32.IsZoomed(self.hwnd):
            return                              # rectangle unchanged = no frame
        # Windows makes a maximized window a border's width too big on every
        # side, because normally that border is off-screen. Take it off again.
        rect = wintypes.RECT.from_address(lparam)
        bx, by = self._border()
        rect.left += bx
        rect.right -= bx
        rect.top += by
        rect.bottom -= by
        if self._taskbar_autohides():
            rect.bottom -= 2                    # keep a strip that can bring it back

    def _hit_test(self, x: int, y: int) -> int:
        u = self._user32
        pt, size = wintypes.POINT(x, y), wintypes.RECT()
        u.ScreenToClient(self.hwnd, ctypes.byref(pt))
        u.GetClientRect(self.hwnd, ctypes.byref(size))
        if not u.IsZoomed(self.hwnd):
            edge = edge_zone(pt.x, pt.y, size.right, size.bottom, self._border()[0])
            if edge is not None:
                return edge
        # Windows works in real pixels, Qt in scaled ones (e.g. at 150%).
        ratio = self._window.devicePixelRatioF()
        zone = self._bar.zone_at(QPoint(int(pt.x / ratio), int(pt.y / ratio)))
        if zone == HTMAXBUTTON:
            self._set_hover(True)
        return zone

    def _set_hover(self, on: bool) -> None:
        button = self._bar.max_button
        if button.native_hover != on:
            button.native_hover = on
            button.update()
        if on:
            self._hover_timer.start()
        else:
            self._hover_timer.stop()

    def _check_hover(self) -> None:
        button = self._bar.max_button
        if not button.rect().contains(button.mapFromGlobal(QCursor.pos())):
            self._set_hover(False)


def native_frame_for(window: QWidget, bar: TitleBar) -> NativeFrame | None:
    """Switch ``window`` to the custom title bar, where that's supported."""
    if sys.platform == "win32" and QGuiApplication.platformName() == "windows":
        return NativeFrame(window, bar)
    for b in bar.buttons:                       # the system's own title bar has these
        b.hide()
    return None
