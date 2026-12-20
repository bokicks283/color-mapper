"""render.py - turn the project into the images the views show (on worker threads).

Two separate jobs:

- :func:`render_views` draws the views themselves. Needed after an edit.
- :func:`render_overlays` fades everything that *isn't* selected. The result
  lies on top of the views, so selecting something only needs this one,
  which keeps clicking around fast on big textures.

``QImage`` (unlike ``QPixmap``) may be created on any thread, so all the
per-pixel work happens here, off the GUI thread.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np
from PySide6.QtGui import QImage

from .. import palette
from ..core import (AlphaEdit, ColorMaskProject, fade_table, look_up_alpha, mask_alpha_table,
                    looks_see_through, view_alpha_table)
from .viewport import array_to_qimage

DIM = 175       # how strongly unselected pixels fade (0-255)
GREY = 128      # what they fade to when the selection is dark (else to black)
ALPHA_FADE = 0xB0081830     # what they fade to in the Alpha view (0xAARRGGBB, premultiplied)
DARK = 70       # brightness (0-255) below which a selected color counts as dark


@dataclass
class RenderInput:
    """Everything a render needs, copied so the project can change meanwhile."""
    rgba: np.ndarray            # the original pixels (never modified by the project)
    inverse: np.ndarray         # pixel -> color index (never modified either)
    colors: np.ndarray          # color index -> the original color (nor this one)
    labels: np.ndarray          # color -> channel (a copy)
    mask_lut: np.ndarray        # channel -> mask corner color
    recon_lut: np.ndarray       # channel -> output color
    opacity: np.ndarray         # channel -> how solid its output color is (0-255)
    # Two tables for core.look_up_alpha. They have one row per channel if the
    # channels' alpha edits differ.
    alpha_table: np.ndarray     # original alpha -> how solid the pixel looks
    mask_alpha: np.ndarray      # original alpha -> alpha in the mask (the Alpha view)
    views: tuple[str, ...]


def render_input(p: ColorMaskProject, views: tuple[str, ...],
                 colors: dict[int, palette.RGBA] | None = None,
                 alpha_edits: list[AlphaEdit] | None = None) -> RenderInput:
    """Collect what :func:`render_views` needs. ``colors`` (channel -> output
    color and opacity) and ``alpha_edits`` (one per channel) replace the
    project's own without changing it: that's how live previews work."""
    mode, edits = p.settings.alpha_mode, alpha_edits or p.alpha_edits
    out = np.array([(colors or {}).get(g) or p.output_rgba(g) for g in range(p.num_groups)],
                   dtype=np.uint8).reshape(-1, 4)
    return RenderInput(
        rgba=p.rgba, inverse=p.inverse, colors=p.colors, labels=p.labels.copy(),
        mask_lut=np.array([palette.SLOT_RGB[k] for k in p.group_slot], dtype=np.uint8),
        recon_lut=out[:, :3], opacity=out[:, 3],
        alpha_table=view_alpha_table(mode, edits), mask_alpha=mask_alpha_table(mode, edits),
        views=views)


def render_views(r: RenderInput) -> dict[str, QImage]:
    """Build a QImage for each requested view."""
    h, w = r.rgba.shape[:2]
    original = r.rgba[..., 3]
    same = np.array_equal(r.alpha_table, np.arange(256))
    alpha = original if same else look_up_alpha(r.alpha_table, original, r.labels, r.inverse)
    out: dict[str, QImage] = {}

    def recolor(lut: np.ndarray, opacity: np.ndarray | None = None) -> QImage:
        img = np.empty((h, w, 4), dtype=np.uint8)
        img[..., :3] = lut[r.labels][r.inverse].reshape(h, w, 3)
        img[..., 3] = alpha
        if opacity is not None and (opacity < 255).any():
            group = r.labels[r.inverse].reshape(h, w)
            img[..., 3] = fade_table(opacity)[group, alpha]
        return array_to_qimage(img)

    if "Original" in r.views:
        img = r.rgba
        if not same:
            img = r.rgba.copy()
            img[..., 3] = alpha
        out["Original"] = array_to_qimage(img)
    if "Alpha" in r.views:                       # the alpha itself, as shades of grey
        grey = alpha if np.array_equal(r.mask_alpha, r.alpha_table) else \
            look_up_alpha(r.mask_alpha, original, r.labels, r.inverse)
        out["Alpha"] = QImage(np.ascontiguousarray(grey).data, w, h, w,
                              QImage.Format.Format_Grayscale8).copy()
    if "Color Map" in r.views:
        out["Color Map"] = recolor(r.mask_lut)
    if "Reconstruction" in r.views:
        out["Reconstruction"] = recolor(r.recon_lut, r.opacity)
    return out


def _draw_pixels(r: RenderInput, lut: np.ndarray, lit: np.ndarray,
                 empty: np.ndarray | None) -> QImage:
    """An overlay image with the 32-bit value ``lut[color]`` for each pixel.

    ``empty`` (a flag per original alpha, in the shape of the alpha tables,
    or None): lit pixels with such an alpha are left see-through.

    numpy uses one processor core for a lookup, but lets other threads run
    meanwhile. So the image is cut into bands of rows that several threads
    fill at the same time, straight into the QImage's memory.
    """
    h, w = r.rgba.shape[:2]
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    out = np.frombuffer(img.bits(), np.uint32).reshape(h, w)     # (4 bytes per pixel: no gaps)
    inverse = r.inverse.reshape(h, w)

    def fill(top: int) -> None:
        rows = slice(top, top + step)
        np.take(lut, inverse[rows], out=out[rows], mode="clip")  # ("clip" skips a slow check)
        if empty is not None:
            out[rows][look_up_alpha(empty, r.rgba[rows, :, 3], r.labels, inverse[rows])
                      & lit[inverse[rows]]] = 0

    step = max(1, 1_000_000 // w)
    with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as threads:
        list(threads.map(fill, range(0, h, step)))
    return img


def render_overlays(r: RenderInput, lit: np.ndarray, counts: np.ndarray,
                    alpha_hist: np.ndarray) -> dict[str, QImage]:
    """For each view, what to lay over it so only the ``lit`` colors stand out.

    - Colors that aren't lit fade to black. If the selection contains dark
      colors, they fade to grey instead: next to black, black can't stand out.
    - Lit pixels that are partly transparent are painted solid, so they can be
      seen. Completely transparent ones (alpha 0) stay invisible, because many
      textures fill their empty areas with some color at alpha 0.
    - In the Alpha view every shade of grey means something, so there the rest
      fades to blue and the selected pixels keep their grey.

    Args:
        lit: For every color, is it selected?
        counts: For every color, how many pixels use it.
        alpha_hist: How many pixels have each original alpha (256 entries).

    Views that need the same overlay get the same image.
    """
    table = r.alpha_table
    texture_see_through = looks_see_through(table, alpha_hist)
    empty = table == 0
    if not alpha_hist[empty.reshape(-1, 256).any(axis=0)].any():
        empty = None
    color_of = {"Original": lambda: r.colors, "Color Map": lambda: r.mask_lut[r.labels],
                "Reconstruction": lambda: r.recon_lut[r.labels]}
    weight = np.maximum(counts[lit], 1)
    made: dict[object, QImage] = {}
    out: dict[str, QImage] = {}
    for view in r.views:
        if view == "Alpha":
            out[view] = _draw_pixels(r, np.where(lit, 0, ALPHA_FADE).astype(np.uint32), lit, None)
            continue
        see_through = texture_see_through or \
            (view == "Reconstruction" and bool((r.opacity < 255).any()))
        shown = color_of[view]().astype(np.uint32)               # (colors, 3)
        bright = shown[lit] @ np.array([0.299, 0.587, 0.114])
        # (a few stray dark pixels in a bright selection don't count)
        dark = weight[bright < DARK].sum() > 0.02 * weight.sum()
        key = (view,) if see_through else dark
        if key not in made:
            # One 32-bit value per pixel (0xAARRGGBB, with the colors already
            # multiplied by the alpha), looked up in one step per pixel.
            level = GREY * DIM // 255 if dark else 0
            fade = DIM << 24 | level << 16 | level << 8 | level
            solid = (255 << 24 | shown[:, 0] << 16 | shown[:, 1] << 8 | shown[:, 2]) \
                if see_through else 0
            made[key] = _draw_pixels(r, np.where(lit, solid, fade).astype(np.uint32), lit, empty)
        out[view] = made[key]
    return out
