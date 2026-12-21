"""palette.py - the 8 RGBCMYWK slots and all the color-space math.

How this fits in
----------------
Everything else in the tool talks about colors; this module is the one place
that knows *what* the 8 output colors are and *how* to convert colors between
the spaces we need:

* **sRGB (0-255 integers)** - what image files store and what you see in
  color pickers / hex codes like ``#FF8800``.
* **Linear RGB (0.0-1.0 floats)** - what the GPU actually does math in.
  Unreal's material parameters (``LinearColor``) are linear, and averaging
  colors is only physically correct in linear space.
* **CIELAB ("Lab")** - a space designed so that the straight-line distance
  between two colors roughly matches how different they *look* to a human.
  We cluster and match colors in Lab so "similar" means "looks similar".

Why exactly 8 colors?
---------------------
The Unreal ``ColorMap`` material function reads the mask's R, G and B channels
and blends 8 colors using only Multiply / OneMinus / Add nodes::

    out = (1-r)(1-g)(1-b) * K  +  r(1-g)(1-b) * R  +  (1-r)g(1-b) * G
        + (1-r)(1-g)b * B      +  (1-r)g b * C     +  r(1-g)b * M
        + r g (1-b) * Y        +  r g b * W

That is *trilinear interpolation* over the 8 corners of the RGB cube. When a
mask pixel sits exactly on a corner (each channel is 0 or 255) exactly one
weight is 1 and the rest are 0, so that pixel shows exactly one slot's color.
That is why our output only ever uses these 8 corner colors.
"""

from __future__ import annotations

import colorsys
from dataclasses import dataclass

import numpy as np

# A "type alias": a name for a type we use everywhere. ``RGB`` reads better
# than ``tuple[int, int, int]``, and if it ever changes, it changes here only.
# Note: plain Python ``int``s, not numpy integers (see core.representative_rgb).
RGB = tuple[int, int, int]
RGBA = tuple[int, int, int, int]     # plus alpha: 0 = invisible, 255 = solid

# ---------------------------------------------------------------------------
# The 8 slots
# ---------------------------------------------------------------------------
# Order matters only for display; each slot is identified by its short key.
# "K" is black (printers call black "K" for "Key", hence RGBCMYK + W).
SLOT_KEYS: tuple[str, ...] = ("R", "G", "B", "C", "M", "Y", "W", "K")

# The exact corner color (sRGB 0-255) each slot writes into the mask.
SLOT_RGB: dict[str, RGB] = {
    "R": (255, 0, 0),
    "G": (0, 255, 0),
    "B": (0, 0, 255),
    "C": (0, 255, 255),
    "M": (255, 0, 255),
    "Y": (255, 255, 0),
    "W": (255, 255, 255),
    "K": (0, 0, 0),
}

# Human-readable names, used in the GUI and text export.
SLOT_NAMES: dict[str, str] = {
    "R": "Red", "G": "Green", "B": "Blue", "C": "Cyan",
    "M": "Magenta", "Y": "Yellow", "W": "White", "K": "Black",
}

# The material-instance parameter that controls each slot's color in
# M_BaseMaterial / MI_ColorMap (e.g. "RedColor"). Exported so you know exactly
# which parameter to paste each hex value into.
SLOT_PARAM: dict[str, str] = {k: f"{SLOT_NAMES[k]}Color" for k in SLOT_KEYS}

# Same corners as a (8, 3) numpy array, in SLOT_KEYS order. Handy for
# vectorised math (computing distances from many colors to all 8 at once).
SLOT_RGB_ARRAY: np.ndarray = np.array([SLOT_RGB[k] for k in SLOT_KEYS], dtype=np.uint8)


# ---------------------------------------------------------------------------
# sRGB  <->  linear RGB
# ---------------------------------------------------------------------------
# sRGB is "gamma encoded": stored values are NOT proportional to light
# intensity. It spends more of the 0-255 range on dark tones, which matches
# human vision. The standard sRGB transfer function is a small linear segment
# near black plus a 2.4 power curve everywhere else.

def srgb_to_linear(rgb: np.ndarray) -> np.ndarray:
    """Convert sRGB values (0-255, any shape ending in 3) to linear floats 0-1.

    Works on a single color ``[255, 128, 0]`` or on a whole array of colors
    at once (shape ``(N, 3)`` or ``(H, W, 3)``) thanks to numpy broadcasting:
    every operation below is applied element-wise to the entire array.
    """
    c = np.asarray(rgb, dtype=np.float64) / 255.0
    # np.where(cond, a, b) picks a where cond is True, otherwise b, per element.
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(lin: np.ndarray) -> np.ndarray:
    """Inverse of :func:`srgb_to_linear`: linear 0-1 floats -> sRGB 0-255 uint8."""
    c = np.clip(np.asarray(lin, dtype=np.float64), 0.0, 1.0)
    s = np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)
    # np.rint rounds to the nearest integer (plain astype would truncate 254.9 -> 254).
    return np.rint(s * 255.0).astype(np.uint8)


# ---------------------------------------------------------------------------
# linear RGB  ->  CIELAB
# ---------------------------------------------------------------------------
# Lab is computed in two hops: linear RGB -> CIE XYZ (a device-independent
# description of a color) -> Lab (a perceptual re-mapping of XYZ).

# Matrix that converts linear sRGB to XYZ, using the D65 white point
# (standard daylight; the white point sRGB is defined with).
_RGB_TO_XYZ = np.array([
    [0.4124564, 0.3575761, 0.1804375],
    [0.2126729, 0.7151522, 0.0721750],
    [0.0193339, 0.1191920, 0.9503041],
])
# XYZ of the D65 reference white; Lab is measured relative to it.
_WHITE_D65 = np.array([0.95047, 1.00000, 1.08883])


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """Convert sRGB 0-255 colors (shape ``(..., 3)``) to CIELAB floats.

    Output channels:
      * L: lightness, 0 (black) .. 100 (white)
      * a: green (negative) .. red (positive)
      * b: blue (negative) .. yellow (positive)

    A Euclidean distance of about 2.3 in Lab is roughly the smallest
    difference a person can notice, which is why clustering here works well.
    """
    lin = srgb_to_linear(rgb)
    # `lin @ M.T` multiplies every color (last axis) by the matrix in one go.
    # For an (N, 3) array that's N matrix-vector products without a loop.
    xyz = lin @ _RGB_TO_XYZ.T
    xyz = xyz / _WHITE_D65

    # The Lab "f" function: a cube root, with a linear piece near zero so it
    # doesn't have an infinite slope at black.
    eps = 216 / 24389     # (6/29)^3
    kappa = 24389 / 27
    f = np.where(xyz > eps, np.cbrt(xyz), (kappa * xyz + 16) / 116)

    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    # np.stack puts the three (...)-shaped arrays back together as (..., 3).
    return np.stack([L, a, b], axis=-1)


# ---------------------------------------------------------------------------
# Color Shift
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ColorShift:
    """One adjustment applied to several output colors (the Color Shift tool).

    Hue, saturation and brightness are changed in HSV, the model color
    pickers use: hue is an angle on the color wheel, saturation how strong
    the color is, value (here "brightness") how light. The tint is mixed in
    last, so "make everything 20% more red" isn't undone by the sliders.
    """
    tint: RGB = (255, 0, 0)
    strength: int = 0         # 0-100: how much of the tint is mixed in
    hue: int = 0              # -180 to 180 degrees
    saturation: int = 0       # -100 (grey) to 100 (twice as strong)
    brightness: int = 0       # -100 (black) to 100 (twice as bright)

    def apply(self, rgb: RGB) -> RGB:
        h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
        h = (h + self.hue / 360) % 1.0
        s = min(1.0, s * (1 + self.saturation / 100))
        v = min(1.0, v * (1 + self.brightness / 100))
        t = self.strength / 100
        r, g, b = (round(255 * c * (1 - t) + tc * t)
                   for c, tc in zip(colorsys.hsv_to_rgb(h, s, v), self.tint))
        return (r, g, b)


# ---------------------------------------------------------------------------
# Hex helpers
# ---------------------------------------------------------------------------

def rgb_to_hex(rgb) -> str:
    """``(255, 136, 0)`` -> ``"FF8800"`` (no ``#``: that's what UE's picker wants)."""
    r, g, b = (int(v) for v in rgb)
    return f"{r:02X}{g:02X}{b:02X}"


def hex_to_rgb(text: str) -> RGB:
    """``"#ff8800"`` or ``"FF8800"`` -> ``(255, 136, 0)``."""
    t = text.strip().lstrip("#")
    if len(t) != 6:
        raise ValueError(f"Expected 6 hex digits, got {text!r}")
    # int(x, 16) parses a base-16 string.
    return (int(t[0:2], 16), int(t[2:4], 16), int(t[4:6], 16))


def hex_to_rgba(text: str) -> tuple[int, int, int, int]:
    """Like :func:`hex_to_rgb`, but also takes 8 digits. The last two are the
    alpha, as in Unreal's color picker; without them it's 255 (solid)."""
    t = text.strip().lstrip("#")
    r, g, b = hex_to_rgb(t[:6])
    if len(t) not in (6, 8):
        raise ValueError(f"Expected 6 or 8 hex digits, got {text!r}")
    return (r, g, b, int(t[6:], 16) if len(t) == 8 else 255)


# How a color code can look: name -> example. Chosen in the preferences.
CODE_STYLES = {"hex": "B64131", "#hex": "#B64131", "hexa": "B64131FF", "#hexa": "#B64131FF"}


def color_code(rgb, alpha: int = 255, style: str = "hex") -> str:
    """A color as text in one of the :data:`CODE_STYLES`. A color that isn't
    solid always gets its two alpha digits, so they can't get lost unnoticed."""
    text = ("#" if style.startswith("#") else "") + rgb_to_hex(rgb)
    return text + f"{alpha:02X}" if style.endswith("a") or alpha < 255 else text


def slot_lab_array() -> np.ndarray:
    """Lab coordinates of the 8 slot corner colors, shape ``(8, 3)``."""
    return srgb_to_lab(SLOT_RGB_ARRAY)
