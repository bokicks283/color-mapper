"""make_icon.py - draw the app icon and write it as .ico and .png.

Run it after changing the design:

    python scripts/make_icon.py

It writes ``src/color_mapper/ui/icons/app.ico`` (every size Windows asks
for, 16 to 256 pixels, for the exe, the taskbar and .cmap files) and
``app.png`` (256 pixels, for the window and the README). Both are committed,
so building the exe doesn't need this script.

The design: a round badge cut into the 8 mask colors, in the order of the
color wheel (red, yellow, green, cyan, blue, magenta) and then white and
black. The colors are the softer ones of the app's badges, with light from
the top left and a thin dark rim, so it stands out on dark and light
taskbars alike.

Each size is drawn on its own instead of shrinking the big one: a 16-pixel
picture shrunk from 256 pixels comes out blurry.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")    # no window needed

import numpy as np
from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QApplication

OUT = Path(__file__).resolve().parents[1] / "src" / "color_mapper" / "ui" / "icons"
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
ORDER = "RYGCBMWK"                               # clockwise from the top
COLORS = {"R": "#d9534a", "Y": "#e6c44a", "G": "#5fb04e", "C": "#4cb8c4", "B": "#4a72c4",
          "M": "#b8549e", "W": "#eeeeee", "K": "#1c1c1c"}


def draw(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rim = max(1.0, size / 24)
    box = QRectF(rim, rim, size - 2 * rim, size - 2 * rim)
    for i, slot in enumerate(ORDER):            # the 8 slices
        slice_ = QPainterPath(box.center())
        slice_.arcTo(box, 90 - i * 45, -45)     # (Qt counts angles counter-clockwise)
        slice_.closeSubpath()
        # Its outline in its own color too: the smoothed edges of two slices
        # side by side would otherwise leave a see-through seam between them.
        color = QColor(COLORS[slot])
        p.setPen(QPen(color, max(.6, size / 160)))
        p.setBrush(color)
        p.drawPath(slice_)
    # Light from the top left, shade towards the bottom right.
    light = QRadialGradient(QPointF(size * .35, size * .3), size * .7)
    light.setColorAt(0, QColor(255, 255, 255, 90))
    light.setColorAt(.6, QColor(255, 255, 255, 0))
    light.setColorAt(1, QColor(0, 0, 0, 70))
    circle = QPainterPath()
    circle.addEllipse(box)
    p.fillPath(circle, light)
    p.setPen(QPen(QColor(0, 0, 0, 160), rim))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(box)
    p.end()
    return img


def to_pillow(img: QImage) -> Image.Image:
    """Qt's picture as Pillow's (Pillow writes the .ico)."""
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    rows = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
    return Image.fromarray(rows[:, :img.width() * 4].reshape(img.height(), img.width(), 4).copy(), "RGBA")


def main() -> int:
    QApplication(sys.argv[:1])
    OUT.mkdir(parents=True, exist_ok=True)
    pictures = [to_pillow(draw(s)) for s in SIZES]
    big = pictures[-1]
    big.save(OUT / "app.png")
    # Pillow writes one picture per size into the .ico, from the ones given.
    big.save(OUT / "app.ico", format="ICO", sizes=[(s, s) for s in SIZES],
             append_images=pictures[:-1])
    print(f"Wrote {OUT / 'app.ico'} and app.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
