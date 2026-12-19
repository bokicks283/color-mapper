"""render.py - turn the project into the images the views show (on worker threads).

Two separate jobs:

- :func:`render_views` draws the views themselves. Needed after an edit.
- :func:`render_overlay` draws the darkening over everything that *isn't*
  selected. It lies on top of the views, so selecting something only
  needs this one, which keeps clicking around fast on big textures.

``QImage`` (unlike ``QPixmap``) may be created on any thread, so all the
per-pixel work happens here, off the GUI thread.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PySide6.QtGui import QImage

from .. import palette
from ..core import ColorMaskProject, Settings
from .viewport import array_to_qimage

DIM = 175       # how dark unselected pixels get (0-255)


@dataclass
class RenderInput:
    """Everything a render needs, copied so the project can change meanwhile."""
    rgba: np.ndarray            # the original pixels (never modified by the project)
    inverse: np.ndarray         # pixel -> color index (never modified either)
    labels: np.ndarray          # color -> channel (a copy)
    mask_lut: np.ndarray        # channel -> mask corner color
    recon_lut: np.ndarray       # channel -> output color
    alpha_table: np.ndarray | None      # old alpha -> new alpha, None = unchanged
    views: tuple[str, ...]


def render_input(p: ColorMaskProject, views: tuple[str, ...],
                 colors: dict[int, palette.RGB] | None = None,
                 settings: Settings | None = None) -> RenderInput:
    """Collect what :func:`render_views` needs. ``colors`` (channel -> output
    color) and ``settings`` (for the alpha edits) replace the project's own
    without changing it: that's how live previews work."""
    s = settings or p.settings
    table = (np.full(256, 255, np.uint8) if s.ignore_alpha else
             s.alpha_table() if s.alpha_edited else None)
    out = [(colors or {}).get(g) or p.output_rgb(g) for g in range(p.num_groups)]
    return RenderInput(
        rgba=p.rgba, inverse=p.inverse, labels=p.labels.copy(),
        mask_lut=np.array([palette.SLOT_RGB[k] for k in p.group_slot], dtype=np.uint8),
        recon_lut=np.array(out, dtype=np.uint8), alpha_table=table, views=views)


def render_views(r: RenderInput) -> dict[str, QImage]:
    """Build a QImage for each requested view."""
    h, w = r.rgba.shape[:2]
    alpha = r.rgba[..., 3] if r.alpha_table is None else r.alpha_table[r.rgba[..., 3]]
    out: dict[str, QImage] = {}

    def recolor(lut: np.ndarray) -> QImage:
        img = np.empty((h, w, 4), dtype=np.uint8)
        img[..., :3] = lut[r.labels][r.inverse].reshape(h, w, 3)
        img[..., 3] = alpha
        return array_to_qimage(img)

    if "Original" in r.views:
        img = r.rgba
        if r.alpha_table is not None:
            img = r.rgba.copy()
            img[..., 3] = alpha
        out["Original"] = array_to_qimage(img)
    if "Color Map" in r.views:
        out["Color Map"] = recolor(r.mask_lut)
    if "Reconstruction" in r.views:
        out["Reconstruction"] = recolor(r.recon_lut)
    return out


def render_overlay(inverse: np.ndarray, lit: np.ndarray, width: int, height: int) -> QImage:
    """See-through where the pixel's color is ``lit``, else half-dark.

    One 32-bit value per pixel (0xAARRGGBB), looked up in one step: "lit?"
    per color -> that color's overlay value -> every pixel using it.
    """
    per_color = np.where(lit, 0, DIM << 24).astype(np.uint32)
    pixels = per_color[inverse]
    img = QImage(pixels.data, width, height, 4 * width, QImage.Format.Format_ARGB32_Premultiplied)
    return img.copy()                        # a copy Qt owns; `pixels` is freed on return
