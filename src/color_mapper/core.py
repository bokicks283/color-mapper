"""core.py - the engine: image analysis, color grouping, slot mapping, export.

How this fits in
----------------
``cli.py`` and the ``ui`` package are thin front-ends. Both create a
:class:`ColorMapProject`, call its methods, and save the results. Nothing in
this file knows about terminals or windows, which makes it easy to test.

The pipeline
------------
1. **Load** the image as RGBA and decide which pixels "count" (alpha policy).
2. **Unique colors**: a 2048x2048 texture has 4 million pixels but usually
   only a few thousand distinct colors. We find the distinct colors once,
   remember which pixel uses which color (the *inverse index*), and from then
   on do all the expensive math on the small list of colors instead of on
   millions of pixels.
3. **Group** the colors into at most 8 groups with *detail-aware merging*:
   colors that sit next to each other a lot in the image (grain, borders)
   are kept apart, colors that rarely touch are merged first. See
   :func:`touch_aware_merge`.
4. **Assign** each group to one of the 8 RGBCMYWK slots.
5. Let the user **edit** groups (merge, split, move colors, change slots).
6. **Render** the mask: look up each pixel's color -> group -> slot corner.
7. **Export** the mask (PNG, TGA, BMP or TIFF), plus each slot's original
   color as hex.

Any resolution
--------------
An 8192x8192 texture has 67 million pixels. Anything that makes a few
full-size temporary arrays per pixel quickly needs many gigabytes, so the
per-pixel steps are written to stay lean: unique colors are found with a
lookup table instead of a sort, the inverse index is stored as int32, and
everything that looks at *neighboring* pixels (detail-aware grouping, the
fidelity numbers) walks the image in bands of rows (:data:`ROW_CHUNK_PIXELS`)
instead of building one giant array of pixel pairs.

Key data (all numpy arrays)
---------------------------
``colors``   (N, 3) uint8   every distinct RGB color in the image
``inverse``  (H*W,) int32   for each pixel, the index of its color in ``colors``
``counts``   (N,)   int     how many *counted* pixels use each color
``labels``   (N,)   int     which group each color belongs to (0..G-1)
``group_slot``      list    slot key ("R", "G", ...) of each group
neighbor pairs      computed on the fly, band by band (see
                    ``_iter_neighbor_pairs``), never stored for the whole image
"""

from __future__ import annotations

import copy
import io
import itertools
import json
import os
import zipfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image

from . import __version__, palette

MAX_GROUPS = len(palette.SLOT_KEYS)  # 8: one group per slot, never more.
# Project files. A .cmap is a ZIP file (like .docx): "project.json" with the
# channels and settings, and the texture's own file in the folder "texture/".
PROJECT_SUFFIX = ".cmap"
OLD_PROJECT_SUFFIX = ".cmproj.json"     # before 1.0: the JSON alone, without the texture
PROJECT_MEMBER = "project.json"
TEXTURE_FOLDER = "texture/"
# The layout of project.json and _colors.json. It goes up only when that
# layout changes in a way older versions can't read, not with every version.
FORMAT = 1
# Detail-aware merging compares every pair of clusters, so images with more
# distinct colors than this are first pre-reduced to this many clusters with
# k-means. 256 keeps each merge step tiny (256 x 256 numbers) while being far
# more colors than any 8-slot result needs.
PRE_REDUCE_COLORS = 256
# K-means looks at every color dozens of times. With more colors than this
# (noisy scans can have millions) it finds the clusters from a random sample of
# this many, and then sorts all colors into them once.
KMEANS_SAMPLE_COLORS = 200_000
# Pixel-pair work is done in bands of rows holding about this many pixels, so
# the temporary arrays stay around 100 MB however big the image is.
ROW_CHUNK_PIXELS = 4_000_000
# Images with more pixels than this find their unique colors with a lookup
# table over all 16.7 million possible colors (fast, fixed ~84 MB) instead of
# sorting every pixel (which needs several pixel-sized temporaries).
LOOKUP_UNIQUE_MIN_PIXELS = 1_000_000
# Images with at most this many distinct colors keep a compact list of which
# colors touch and how often (at most N*N/2 entries, built in one pass and
# reused). Busier images (noisy, photo-sourced) could have tens of millions of
# touching color pairs, so for them the pixels are re-walked band by band.
COMPACT_PAIRS_MAX_COLORS = 2048

# Export file types: name -> (file extension, Pillow format name). All are
# lossless on purpose: JPG/lossy WEBP blur the hard edges between slots and
# invent in-between colors the material would read as wrong slots.
IMAGE_FORMATS: dict[str, tuple[str, str]] = {
    "png": (".png", "PNG"),
    "tga": (".tga", "TGA"),
    "bmp": (".bmp", "BMP"),
    "tiff": (".tif", "TIFF"),
}


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

# What the image's alpha channel can mean (see Settings.alpha_mode).
ALPHA_MODES = ("transparency", "data", "ignore")


@dataclass
class Settings:
    """User-tunable options.

    A ``@dataclass`` auto-generates ``__init__``, ``__repr__`` and ``__eq__``
    from the annotated fields, so ``Settings(k=5)`` just works.

    Attributes:
        k: How many groups auto-suggest should create (1-8).
        alpha_threshold: Pixels with alpha *below* this (0-255) are treated as
            transparent: ignored when grouping, and their alpha is kept in the
            output. 0 means every pixel counts.
        alpha_mode: What the image's alpha means, one of :data:`ALPHA_MODES`.
            "transparency": how see-through a pixel is. "data": something else
            (roughness, a height map...); every pixel counts, and the alpha is
            written to the mask exactly as it is. "ignore": every pixel counts
            and the mask is fully opaque.
        seed: Random seed for k-means, so the same image always gives the
            same suggestion.
        detail_balance: How auto-grouping trades detail for color accuracy
            (the ``λ`` of :func:`touch_aware_merge`). Lower keeps more
            neighbor contrast (grain, borders); higher keeps each group's
            color closer to its members. 1.0 is a good default; 0 ignores
            accuracy completely.
        image_format: File type for exported images, a key of
            :data:`IMAGE_FORMATS` ("png", "tga", "bmp" or "tiff").
    """
    k: int = 8
    alpha_threshold: int = 8
    alpha_mode: str = "transparency"
    seed: int = 0
    detail_balance: float = 1.0
    image_format: str = "png"

    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        """Settings from a project file. Unknown names are skipped, missing
        ones get their default. Before version 0.3.0 the alpha mode was a
        yes/no setting called ``ignore_alpha``."""
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        if "channel_count" in data:              # (called "k" before 1.0)
            known["k"] = data["channel_count"]
        if data.get("ignore_alpha"):
            known.setdefault("alpha_mode", "ignore")
        return cls(**known)

    def to_dict(self) -> dict:
        """For JSON files, which call ``k`` "channel_count"."""
        values = asdict(self)
        return {"channel_count": values.pop("k"), **values}

    def validate(self) -> None:
        if not 1 <= self.k <= MAX_GROUPS:
            raise ValueError(f"k must be between 1 and {MAX_GROUPS}, got {self.k}")
        if not 0 <= self.alpha_threshold <= 255:
            raise ValueError(f"alpha_threshold must be 0-255, got {self.alpha_threshold}")
        if not self.detail_balance >= 0:     # `not >=` also rejects NaN
            raise ValueError(f"detail_balance must be 0 or more, got {self.detail_balance}")
        if self.image_format not in IMAGE_FORMATS:
            raise ValueError(f"image_format must be one of {', '.join(IMAGE_FORMATS)}, "
                             f"got {self.image_format!r}")
        if self.alpha_mode not in ALPHA_MODES:
            raise ValueError(f"alpha_mode must be one of {', '.join(ALPHA_MODES)}, "
                             f"got {self.alpha_mode!r}")


@dataclass(frozen=True)
class AlphaEdit:
    """How one channel's transparency is changed. (``frozen`` means the values
    of an AlphaEdit never change, so channels and undo steps can share one.)

    Attributes:
        strength: Percent the alpha is multiplied by (0-200, 100 = unchanged).
        contrast: -100 (flat grey) to 100 (every value becomes fully
            transparent or fully opaque); 0 = unchanged.
        invert: Swap transparent and opaque.
    """
    strength: int = 100
    contrast: int = 0
    invert: bool = False

    def validate(self) -> None:
        if not 0 <= self.strength <= 200:
            raise ValueError(f"alpha strength must be 0-200, got {self.strength}")
        if not -100 <= self.contrast <= 100:
            raise ValueError(f"alpha contrast must be -100 to 100, got {self.contrast}")

    def table(self) -> np.ndarray:
        """The edit as a 256-entry lookup table: old alpha -> new alpha.

        Alpha only has 256 possible values, so instead of doing the math for
        millions of pixels we do it 256 times and look each pixel up. The
        order is invert, then contrast (around the middle), then strength.
        """
        a = np.arange(256) / 255.0
        if self.invert:
            a = 1.0 - a
        c = self.contrast / 100.0
        # Slope through the middle: 0 (flat) at -100, 1 at 0, vertical at 100.
        slope = 1.0 + c if c <= 0 else 1.0 / max(1e-6, 1.0 - c)
        a = (a - 0.5) * slope + 0.5
        a = a.clip(0, 1) * (self.strength / 100.0)
        return (a * 255).round().clip(0, 255).astype(np.uint8)


NO_ALPHA_EDIT = AlphaEdit()


def mask_alpha_table(mode: str, edits: list[AlphaEdit]) -> np.ndarray:
    """Alpha in the image -> alpha in the exported mask, for the alpha mode
    ``mode`` and one edit per channel (they apply to transparency only).

    One table of 256 entries if it's the same for every channel, else one
    table per channel: ``[channel, alpha]``. :func:`look_up_alpha` uses both.
    """
    if mode == "ignore":
        return np.full(256, 255, dtype=np.uint8)
    if mode == "data" or not edits:
        return np.arange(256, dtype=np.uint8)
    if len(set(edits)) == 1:
        return edits[0].table()
    return np.stack([e.table() for e in edits])


def view_alpha_table(mode: str, edits: list[AlphaEdit]) -> np.ndarray:
    """Like :func:`mask_alpha_table`: alpha in the image -> how solid the
    pixel looks. Other data in the alpha doesn't make it see-through."""
    if mode == "transparency":
        return mask_alpha_table(mode, edits)
    return np.full(256, 255, dtype=np.uint8)


def look_up_alpha(table: np.ndarray, alpha: np.ndarray, labels: np.ndarray,
                  inverse: np.ndarray) -> np.ndarray:
    """Every pixel's alpha after the edits in ``table`` (from
    :func:`mask_alpha_table` or :func:`view_alpha_table`).

    ``labels`` (color -> channel) and ``inverse`` (pixel -> color) tell which
    channel's table a pixel needs, if they aren't all the same.
    """
    if table.ndim == 1:
        return table[alpha]
    return table[labels.astype(np.uint8)[inverse].reshape(alpha.shape), alpha]


# ---------------------------------------------------------------------------
# Small numpy helpers
# ---------------------------------------------------------------------------

def _pack_rgb(rgb: np.ndarray) -> np.ndarray:
    """Pack (..., 3) uint8 colors into single uint32 integers 0xRRGGBB.

    Why: ``np.unique`` on rows of a 2-D array is slow, but on a flat array of
    integers it's a fast sort. Packing turns each color into one sortable
    number: red goes into bits 16-23, green into 8-15, blue into 0-7.

    Built one channel at a time with in-place operations (``<<=``, ``|=``),
    so a huge image needs one uint32 array, not four.
    """
    rgb = np.asarray(rgb)
    packed = rgb[..., 0].astype(np.uint32)
    packed <<= 8
    packed |= rgb[..., 1]
    packed <<= 8
    packed |= rgb[..., 2]
    return packed


def _unpack_rgb(packed: np.ndarray) -> np.ndarray:
    """Inverse of :func:`_pack_rgb`: uint32 0xRRGGBB -> (..., 3) uint8."""
    return np.stack([(packed >> 16) & 255, (packed >> 8) & 255, packed & 255],
                    axis=-1).astype(np.uint8)


def image_to_rgba8(image: Image.Image) -> np.ndarray:
    """Any Pillow image -> (H, W, 4) uint8 RGBA array.

    ``image.convert("RGBA")`` handles most modes (RGB, palette, grayscale,
    CMYK, ...), but not high-bit-depth ones: Pillow *clips* 16-bit grayscale
    to 0-255 (so almost everything turns white) and float images in 0..1
    come out nearly black. Those are scaled to 8 bits here first.
    (16-bit RGB/RGBA files are already reduced to 8 bits by Pillow on load.)
    """
    if image.mode.startswith("I;16") or image.mode in ("I", "F"):
        arr = np.asarray(image, dtype=np.float64)
        if image.mode == "F" and arr.size and np.nanmax(arr) <= 1.0:
            arr = arr * 255.0                      # float image stored as 0..1
        elif image.mode != "F" and (image.mode.startswith("I;16") or
                                    (arr.size and arr.max() > 255)):
            arr = arr / 257.0                      # 0..65535 -> 0..255
        gray = np.nan_to_num(arr).round().clip(0, 255).astype(np.uint8)
        alpha = np.full_like(gray, 255)
        return np.stack([gray, gray, gray, alpha], axis=-1)
    if image.mode != "RGBA":
        image = image.convert("RGBA")
    return np.asarray(image, dtype=np.uint8)


def _unique_colors(packed: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Distinct packed colors (sorted) and each pixel's index into them.

    Small images use ``np.unique``, which sorts all pixels. For big images a
    *lookup table* is much lighter: there are only 2**24 possible RGB colors,
    so we tick each color that occurs in a 16.7-million-entry yes/no table,
    list the ticked ones (already sorted), and number them. Then each pixel's
    index is just ``table[pixel_color]``. No sort, and only one pixel-sized
    result array.
    """
    if packed.size < LOOKUP_UNIQUE_MIN_PIXELS:
        uniq, inverse = np.unique(packed, return_inverse=True)
        return uniq.astype(np.uint32), inverse.ravel().astype(np.int32)
    present = np.zeros(1 << 24, dtype=bool)
    present[packed] = True
    uniq = np.flatnonzero(present).astype(np.uint32)
    del present
    table = np.zeros(1 << 24, dtype=np.int32)
    table[uniq] = np.arange(len(uniq), dtype=np.int32)
    return uniq, table[packed]


def _sq_dists(points: np.ndarray, centers: np.ndarray) -> np.ndarray:
    """Squared Euclidean distance from every point to every center.

    Broadcasting: ``points[:, None, :]`` has shape (N, 1, 3) and
    ``centers[None, :, :]`` has shape (1, K, 3). Subtracting them makes numpy
    "stretch" both to (N, K, 3), i.e. every point minus every center, with no
    Python loop. Summing the last axis gives an (N, K) distance table.
    """
    diff = points[:, None, :] - centers[None, :, :]
    return np.einsum("nkd,nkd->nk", diff, diff)  # sum of squares over d, fast


def _nearest(points: np.ndarray, centers: np.ndarray, chunk: int = 2_000_000) -> np.ndarray:
    """Index of the nearest center for each point.

    Speed trick: expand the squared distance as
    ``|p - c|² = |p|² - 2·p·c + |c|²``. ``|p|²`` is the same for every
    center, so it can't change which center is nearest and we drop it. What's
    left, ``|c|² - 2·p·c``, is one matrix multiply (``points @ centers.T``),
    which numpy hands to BLAS, a highly optimized math library. That's many
    times faster than building the (N x K x 3) difference array that
    :func:`_sq_dists` uses, and it matters when k-means has to sort
    20,000 colors into 256 clusters.

    Processed in chunks of about ``chunk`` distances so the (N x K)
    temporary never gets huge when N is millions (e.g. noisy photos).
    """
    out = np.empty(len(points), dtype=np.int64)
    centers = np.asarray(centers, dtype=np.float64)
    c2 = (centers ** 2).sum(axis=1)
    step = max(1, chunk // max(1, len(centers)))
    for start in range(0, len(points), step):
        p = np.asarray(points[start:start + step], dtype=np.float64)
        out[start:start + step] = (c2[None, :] - 2.0 * (p @ centers.T)).argmin(axis=1)
    return out


# ---------------------------------------------------------------------------
# Weighted k-means
# ---------------------------------------------------------------------------

def weighted_kmeans(points: np.ndarray, weights: np.ndarray, k: int,
                    seed: int = 0, max_iter: int = 60) -> np.ndarray:
    """Group ``points`` into ``k`` clusters; return a cluster label per point.

    k-means in one paragraph: guess k "centers", assign every point to its
    nearest center, move each center to the (weighted) average of its points,
    and repeat until nothing changes. Each round can only lower the total
    distance, so it settles quickly.

    Why *weighted*: our points are unique colors, not pixels. A color used by
    100,000 pixels must pull its center much harder than a stray anti-aliasing
    color used by 3 pixels, so each color counts ``weights[i]`` times.

    Seeding uses **k-means++**: the first center is picked at random
    (weighted), and every next one is picked with probability proportional to
    its squared distance from the nearest existing center. That spreads the
    starting centers out and avoids most bad local minima.

    Args:
        points: (N, D) float array (we pass Lab colors, so D = 3).
        weights: (N,) non-negative weights (pixel counts).
        k: Number of clusters. Reduced automatically if there are fewer
            distinct points than k.
        seed: RNG seed for reproducible results.
        max_iter: Safety cap on iterations.

    Returns:
        (N,) int array of labels 0..k'-1, where k' <= k. Labels are numbered
        by descending total weight, so label 0 is the most-used group.
    """
    n = len(points)
    if n == 0:
        return np.zeros(0, dtype=np.int64)
    w = np.asarray(weights, dtype=np.float64)
    if w.sum() <= 0:          # e.g. all members transparent: treat equally
        w = np.ones(n)
    # Only points with weight can seed centers; we can't have more clusters
    # than distinct weighted points.
    k = int(min(k, np.count_nonzero(w > 0)))
    rng = np.random.default_rng(seed)

    # --- k-means++ seeding -------------------------------------------------
    centers = np.empty((k, points.shape[1]))
    centers[0] = points[rng.choice(n, p=w / w.sum())]
    closest = _sq_dists(points, centers[:1])[:, 0]
    for i in range(1, k):
        prob = closest * w
        if prob.sum() <= 0:            # every point already sits on a center
            break
        centers[i] = points[rng.choice(n, p=prob / prob.sum())]
        closest = np.minimum(closest, _sq_dists(points, centers[i:i + 1])[:, 0])

    # --- Lloyd iterations --------------------------------------------------
    labels = _nearest(points, centers)
    for _ in range(max_iter):
        # New center = weighted mean of its points. np.bincount sums weights
        # per label in one vectorised call (much faster than a loop).
        totals = np.bincount(labels, weights=w, minlength=k)
        for d in range(points.shape[1]):
            sums = np.bincount(labels, weights=w * points[:, d], minlength=k)
            # Where a cluster has no weight, keep the old center.
            centers[:, d] = np.where(totals > 0, sums / np.maximum(totals, 1e-12), centers[:, d])
        new_labels = _nearest(points, centers)
        if np.array_equal(new_labels, labels):
            break                       # converged
        labels = new_labels

    return _relabel_by_weight(labels, w)


def _cluster(points: np.ndarray, weights: np.ndarray, k: int, seed: int) -> np.ndarray:
    """:func:`weighted_kmeans`, fitted on a sample when there are very many
    points (see :data:`KMEANS_SAMPLE_COLORS`)."""
    n = KMEANS_SAMPLE_COLORS
    if len(points) <= n:
        return weighted_kmeans(points, weights, k, seed=seed)
    pick = np.random.default_rng(seed).choice(len(points), n, replace=False)
    labels = weighted_kmeans(points[pick], weights[pick], k, seed=seed)
    totals = np.bincount(labels, weights=weights[pick])
    centers = np.stack([np.bincount(labels, weights=weights[pick] * points[pick, d]) / totals
                        for d in range(points.shape[1])], axis=1)
    return _relabel_by_weight(_nearest(points, centers), weights)


def _relabel_by_weight(labels: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Renumber labels 0..G-1 by descending total weight, dropping empty ones."""
    uniq = np.unique(labels)
    totals = np.array([weights[labels == u].sum() for u in uniq])
    order = uniq[np.argsort(-totals, kind="stable")]
    remap = np.empty(labels.max() + 1, dtype=np.int64)
    remap[order] = np.arange(len(order))
    return remap[labels]


# ---------------------------------------------------------------------------
# Detail-aware merging
# ---------------------------------------------------------------------------

def touch_aware_merge(lab: np.ndarray, weights: np.ndarray, touch: np.ndarray,
                      k: int, detail_balance: float = 1.0) -> np.ndarray:
    """Group colors into ``k`` piles while keeping visible detail.

    The problem with plain k-means: it only asks "how *similar* are these
    colors?". Wood grain is made of colors that are very similar but sit
    right next to each other, so k-means merges them and the grain vanishes.
    Two colors that are quite different but never touch (say, the same
    plank tone in two far-apart planks) could share a slot without anyone
    noticing, yet k-means keeps them apart.

    This function also asks "how often do these colors *touch*?" It's a
    bottom-up ("agglomerative") clustering:

    1. Start with every color as its own pile.
    2. For every pair of piles, compute the cost of merging them::

           cost = distance * (touch + detail_balance * accuracy_weight)

       - ``distance`` is how different the two piles look (Lab ΔE).
       - ``touch`` is how many neighboring pixel pairs straddle the two
         piles. After a merge those neighbors become the same color, so
         ``touch * distance`` is the *contrast we'd erase*.
       - ``accuracy_weight = 2*wa*wb / (wa+wb)`` measures how far the
         merged average drifts from the real pixels. With wa, wb the pixel
         counts, ``accuracy_weight * distance`` is exactly the total color
         error (in ΔE per pixel) the merge adds. Big piles are expensive
         to pull off-color.
    3. Merge the cheapest pair, update that one row of costs, repeat until
       only ``k`` piles are left.

    Both terms count pixels times ΔE, so they're in the same units and
    ``detail_balance`` = 1 weighs them equally.

    Args:
        lab: (M, 3) Lab color of each starting pile.
        weights: (M,) pixel count of each pile.
        touch: (M, M) symmetric matrix: ``touch[a, b]`` = number of
            neighboring pixel pairs where one pixel is in pile a and the
            other in pile b. The diagonal is ignored.
        k: Number of piles to end with (fewer if M < k).
        detail_balance: The ``λ`` above. 0 = only protect detail; large =
            behaves like plain color clustering.

    Returns:
        (M,) labels 0..k'-1, numbered by descending pixel count (like
        :func:`weighted_kmeans`).
    """
    m = len(lab)
    if m == 0:
        return np.zeros(0, dtype=np.int64)
    w = np.asarray(weights, dtype=np.float64).copy()
    if w.sum() <= 0:                     # e.g. fully transparent image
        w = np.ones(m)
    start_w = w.copy()
    means = np.asarray(lab, dtype=np.float64).copy()
    T = np.asarray(touch, dtype=np.float64).copy()
    np.fill_diagonal(T, 0)
    lam = float(detail_balance)
    alive = np.ones(m, dtype=bool)
    owner = np.arange(m)                 # owner[i] = pile that start pile i is in now

    def merge_cost(a: np.ndarray | int, b: np.ndarray | int) -> np.ndarray:
        """Cost of merging pile(s) a with pile(s) b, via broadcasting."""
        dist = np.sqrt(((means[a] - means[b]) ** 2).sum(axis=-1))
        accuracy = 2 * w[a] * w[b] / np.maximum(w[a] + w[b], 1e-12)
        return dist * (T[a, b] + lam * accuracy)

    # The full (M, M) cost table, built once. Index arrays shaped (M, 1) and
    # (1, M) broadcast to every pair, like _sq_dists does.
    rows = np.arange(m)
    cost = merge_cost(rows[:, None], rows[None, :])
    np.fill_diagonal(cost, np.inf)       # a pile can't merge with itself

    for _ in range(m - max(1, k)):
        # argmin of the flattened table, turned back into (row, column).
        a, b = divmod(int(np.argmin(cost)), m)
        a, b = min(a, b), max(a, b)      # keep the lower index as the survivor
        total = w[a] + w[b]
        if total > 0:
            means[a] = (w[a] * means[a] + w[b] * means[b]) / total
        else:                            # two zero-weight piles: plain average
            means[a] = (means[a] + means[b]) / 2
        w[a] = total
        # Neighbors of b are now neighbors of a.
        T[a, :] += T[b, :]
        T[:, a] += T[:, b]
        T[a, a] = 0
        alive[b] = False
        owner[owner == b] = a
        # Only row/column a changed; b is gone (infinite cost = never picked).
        cost[b, :] = np.inf
        cost[:, b] = np.inf
        new = merge_cost(a, rows)
        new[~alive] = np.inf
        new[a] = np.inf
        cost[a, :] = new
        cost[:, a] = new

    return _relabel_by_weight(owner, start_w)


# ---------------------------------------------------------------------------
# Slot assignment
# ---------------------------------------------------------------------------

def assign_slots(group_lab: np.ndarray) -> list[str]:
    """Give each group a distinct slot so total color distance is smallest.

    This is the classic *assignment problem*. With at most 8 groups and 8
    slots there are at most 8! = 40,320 possibilities, so we simply try them
    all with numpy (a fraction of a second) instead of pulling in scipy's
    Hungarian-algorithm solver.

    Result: a reddish group lands on R, a dark group on K, etc., so the mask
    loosely resembles the original. (The slot choice doesn't change the final
    look in Unreal, since you paste the original colors back in, but it
    makes the mask easier to read.)

    Args:
        group_lab: (G, 3) Lab color of each group's representative color.

    Returns:
        List of G slot keys, e.g. ``["K", "R", "W"]``.
    """
    g = len(group_lab)
    if g == 0:
        return []
    cost = np.sqrt(_sq_dists(group_lab, palette.slot_lab_array()))  # (G, 8)
    # Every ordered choice of G distinct slots out of 8, as an index array.
    perms = np.array(list(itertools.permutations(range(MAX_GROUPS), g)))  # (P, G)
    # cost[group i, slot perms[p, i]] summed over i, for every permutation p.
    totals = cost[np.arange(g), perms].sum(axis=1)
    best = perms[totals.argmin()]
    return [palette.SLOT_KEYS[s] for s in best]


# ---------------------------------------------------------------------------
# Saving images
# ---------------------------------------------------------------------------

def _is_opaque(image: Image.Image) -> bool:
    """True if the image has no alpha channel or every pixel's alpha is 255."""
    if image.mode != "RGBA":
        return True
    return bool(np.asarray(image.getchannel("A")).min() == 255)


def looks_see_through(table: np.ndarray, alpha_hist: np.ndarray) -> bool:
    """Does any pixel look (partly) transparent with this alpha table?

    ``alpha_hist`` is how many pixels have each original alpha. With one table
    per channel it isn't known which channel those pixels are in, so this can
    say yes for a few odd images that are solid. That only costs some time."""
    return bool(alpha_hist[(table.reshape(-1, 256) < 255).any(axis=0)].any())


class ProjectError(ValueError):
    """A project file that can't be used. The message says why, for people."""


def check_format(data: object, name: str) -> dict:
    """``data`` if it looks like a project this version can read."""
    if not isinstance(data, dict):
        raise ProjectError(f"{name} isn't a Color Mapper project.")
    fmt = data.get("format", 1)                  # (projects before 1.0 have none)
    if not isinstance(fmt, int):
        raise ProjectError(f"{name} isn't a Color Mapper project.")
    if fmt > FORMAT:
        raise ProjectError(f"{name} was saved by a newer version of Color Mapper. Please update.")
    return data


def read_project(path: str | Path) -> dict:
    """The channels and settings of a project file: a .cmap, or the JSON of
    a project from before 1.0. The texture isn't read."""
    path = Path(path)
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                raw = z.read(PROJECT_MEMBER)
        else:
            raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8"))
    except (KeyError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProjectError(f"{path.name} isn't a Color Mapper project.") from exc
    return check_format(data, path.name)


def read_cmap(path: Path) -> tuple[dict, str, bytes]:
    """A .cmap's project, and the name and bytes of its texture."""
    data = read_project(path)
    if not zipfile.is_zipfile(path):
        raise ProjectError(f"{path.name} is a project from before 1.0, without its texture. Open "
                           "the texture first, then use File > Use channels from a project.")
    with zipfile.ZipFile(path) as z:
        members = [n for n in z.namelist() if n.startswith(TEXTURE_FOLDER) and not n.endswith("/")]
        if not members:
            raise ProjectError(f"{path.name} has no texture in it.")
        return data, members[0], z.read(members[0])


@dataclass(frozen=True)
class TextureFile:
    """Where the texture's own file can be read again, to put it into a
    project when saving. (Not kept in memory: an 8k TGA is 268 MB.)

    ``path`` is the texture itself, or the .cmap holding it as ``member``.
    ``stamp`` (size and time of the last change) tells whether the file is
    still the one that was opened.
    """
    name: str
    path: Path
    member: str | None = None
    stamp: tuple[int, int] = (0, 0)

    @classmethod
    def at(cls, path: str | Path, name: str | None = None, member: str | None = None) -> "TextureFile":
        path = Path(path)
        st = path.stat()
        return cls(Path(name or path.name).name, path, member, (st.st_size, st.st_mtime_ns))

    def read(self) -> bytes | None:
        """The file's bytes, or None if it changed or is gone since."""
        try:
            st = self.path.stat()
            if (st.st_size, st.st_mtime_ns) != self.stamp:
                return None
            if self.member is None:
                return self.path.read_bytes()
            with zipfile.ZipFile(self.path) as z:
                return z.read(self.member)
        except (OSError, KeyError, zipfile.BadZipFile):
            return None


def _read_alpha_edit(project: dict, group: dict) -> AlphaEdit:
    """A channel's alpha edits from a project file. Test builds before 0.3.0
    saved one set for the whole image, among the settings."""
    old, new = project.get("settings", {}), group.get("alpha_edits", {})
    edit = AlphaEdit(int(new.get("strength", old.get("alpha_strength", 100))),
                     int(new.get("contrast", old.get("alpha_contrast", 0))),
                     bool(new.get("invert", old.get("alpha_invert", False))))
    edit.validate()
    return edit


def fade_table(opacity: list[int] | np.ndarray) -> np.ndarray:
    """Table ``[group, alpha]`` -> alpha multiplied by the group's opacity."""
    return np.round(np.outer(opacity, np.arange(256)) / 255).astype(np.uint8)


def bad_file_name(name: str) -> str:
    """Why Windows wouldn't accept ``name`` for a file, or "" if it would."""
    bad = sorted({c for c in name if c in '<>:"/\\|?*' or ord(c) < 32})
    if bad:
        shown = " ".join(c for c in bad if ord(c) >= 32) or "control characters"
        return f"A file name can't contain {shown}"
    # Names of old devices. "con.png" doesn't work either, so only the first part counts.
    devices = {"CON", "PRN", "AUX", "NUL", *(f"{d}{i}" for d in ("COM", "LPT") for i in range(1, 10))}
    if name.split(".")[0].strip().upper() in devices:
        return f"Windows doesn't allow files called {name}."
    return ""


def _check_format_can_store(image: Image.Image, fmt: str) -> None:
    """Raise ValueError if ``fmt`` would silently lose part of ``image``.

    Pillow writes BMP without alpha, so a BMP of a mask with transparent
    pixels would quietly turn them opaque.
    """
    if fmt == "bmp" and not _is_opaque(image):
        raise ValueError("BMP can't store transparency or other alpha data. Use PNG, TGA "
                         "or TIFF, or set the alpha mode to Ignore.")


def save_image(image: Image.Image, path: str | Path, fmt: str, tga_rle: bool = False) -> None:
    """Save ``image`` as ``fmt`` (a key of :data:`IMAGE_FORMATS`), losslessly.

    - PNG and TIFF: RGBA, as before (TIFF with lossless LZW compression).
    - TGA and BMP: 24-bit RGB when every pixel is opaque (the most compatible
      form; Unreal then makes a texture without an alpha channel), 32-bit
      RGBA otherwise (TGA only, see :func:`_check_format_can_store`). TGA is
      uncompressed unless ``tga_rle`` is set.
    """
    if fmt not in IMAGE_FORMATS:
        raise ValueError(f"Unknown image format {fmt!r}")
    _check_format_can_store(image, fmt)
    pil_format = IMAGE_FORMATS[fmt][1]
    options: dict = {}
    if fmt in ("tga", "bmp") and _is_opaque(image):
        image = image.convert("RGB")
    if fmt == "tga":
        options["compression"] = "tga_rle" if tga_rle else None
    elif fmt == "tiff":
        options["compression"] = "tiff_lzw"
    image.save(path, pil_format, **options)


# ---------------------------------------------------------------------------
# The project: one image + its grouping
# ---------------------------------------------------------------------------

@dataclass
class GroupInfo:
    """A read-only summary of one group, for display and export."""
    index: int
    slot: str
    rep_rgb: palette.RGB                # representative (average) color
    pixel_count: int
    coverage: float                     # fraction 0..1 of counted pixels
    member_idx: np.ndarray              # indices into project.colors, by usage


@dataclass
class Snapshot:
    """Everything the user can edit, copied (one step of the undo stack)."""
    labels: np.ndarray
    group_slot: list[str]
    output_colors: list[palette.RGB | None]
    output_alpha: list[int]
    alpha_edits: list[AlphaEdit]
    order: list[int]
    settings: Settings


class ColorMapProject:
    """An image, its unique-color analysis, and the editable color->slot mapping.

    Typical use::

        proj = ColorMapProject.from_file("crate.png", Settings(k=6))
        proj.auto_group()                 # suggest groups + slots
        proj.merge_groups(4, 2)           # optional manual edits
        proj.export("out/")               # write mask + colors
    """

    # -- construction -------------------------------------------------------

    def __init__(self, image: Image.Image, settings: Settings | None = None,
                 source_path: str | Path | None = None, texture: TextureFile | None = None):
        self.settings = settings or Settings()
        self.settings.validate()
        self.source_path = Path(source_path) if source_path else None
        self.texture = texture                   # its file, for saving projects

        # Convert to RGBA so every image (RGB, palette, grayscale, 16-bit...)
        # looks the same to the rest of the code: (H, W, 4) uint8.
        self.rgba = image_to_rgba8(image)
        self.height, self.width = self.rgba.shape[:2]
        if self.height == 0 or self.width == 0:
            raise ValueError(f"The image is empty ({self.width}x{self.height} pixels).")

        # Distinct colors + inverse index (see module docstring).
        packed = _pack_rgb(self.rgba).ravel()   # _pack_rgb only reads R, G, B
        uniq, self.inverse = _unique_colors(packed)
        del packed
        self.colors = _unpack_rgb(uniq)
        self.colors_lab = palette.srgb_to_lab(self.colors)
        self._colors_linear = palette.srgb_to_linear(self.colors)
        self._packed_colors = uniq          # sorted: lets us look colors up fast

        self.labels = np.zeros(len(self.colors), dtype=np.int64)
        self.group_slot: list[str] = []
        # The color the user picked for each group, or None to use the
        # average of its original colors. Always as long as group_slot.
        self.output_colors: list[palette.RGB | None] = []
        # How solid each group's output color is: 255 = fully.
        self.output_alpha: list[int] = []
        # How each group's transparency is changed (the "Alpha edits").
        self.alpha_edits: list[AlphaEdit] = []
        # The groups in the order the user wants to see them. Only for
        # display: nothing that's exported depends on it.
        self.order: list[int] = []
        self._alpha_hist: np.ndarray | None = None
        self._update_counts()

    @classmethod
    def from_file(cls, path: str | Path, settings: Settings | None = None) -> "ColorMapProject":
        """Open an image file (PNG, TGA, JPG, BMP...) and build a project.

        ``@classmethod`` means it's called on the class itself
        (``ColorMapProject.from_file(...)``) and receives the class as
        ``cls``, a common pattern for "alternative constructors".
        """
        # Pillow refuses images above ~179 megapixels (and warns above ~89)
        # as a guard against "decompression bomb" files from the internet.
        # These are the user's own textures, so any size is allowed. The old
        # limit is restored afterwards so other code using Pillow is unaffected.
        return cls._decode(path, settings, path, TextureFile.at(path))

    @classmethod
    def _decode(cls, source: str | Path | io.BytesIO, settings: Settings | None,
                source_path: str | Path, texture: TextureFile) -> "ColorMapProject":
        old_limit = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = None
        try:
            with Image.open(source) as img:
                img.load()  # read pixels now, before the file is closed
                return cls(img, settings, source_path=source_path, texture=texture)
        finally:
            Image.MAX_IMAGE_PIXELS = old_limit

    @classmethod
    def open_project(cls, path: str | Path) -> "ColorMapProject":
        """Open a .cmap: its texture, with its channels and settings.

        ``source_path`` becomes the texture's name next to the .cmap, so
        exports go there and keep the texture's name.
        """
        path = Path(path)
        data, member, raw = read_cmap(path)
        name = Path(member).name
        try:
            project = cls._decode(io.BytesIO(raw), None, path.parent / name,
                                  TextureFile.at(path, name, member))
        except (OSError, ValueError) as exc:     # (Pillow: not an image it can read)
            raise ProjectError(f"The texture in {path.name} can't be read: {exc}") from exc
        project.apply_project(data)
        return project

    # -- alpha policy -------------------------------------------------------

    def _update_counts(self) -> None:
        """Recompute which pixels count, and how many counted pixels per color.

        Called at load and by :meth:`_sync_counts`.
        """
        self._counted_with = self._alpha_state(self.settings, self.alpha_edits, self.labels)
        if self.settings.alpha_mode != "transparency":
            counted = np.ones(self.inverse.shape, dtype=bool)
        else:
            counted = self.alpha_channel().ravel() >= self.settings.alpha_threshold
        self.counted_mask = counted
        # bincount over the inverse index of counted pixels = pixels per color.
        self.counts = np.bincount(self.inverse[counted], minlength=len(self.colors))
        self.total_counted = int(counted.sum())
        # Which pixels count changed, so the cached neighbor statistics must
        # be rebuilt. They're computed lazily, on first use:
        # the touch matrix used by auto_group: (key, matrix)
        self._touch_cache: tuple[tuple, np.ndarray] | None = None
        # the grouping-independent part of fidelity_report: (pairs, contrast)
        self._fidelity_base: tuple[int, float] | None = None
        # the compact color-pair list (a, b, count), for images with few colors
        self._pairs_cache: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None
        # the big-image pre-reduce: (seed, labels)
        self._pre_reduce: tuple[int, np.ndarray] | None = None
        # the result of color_alpha
        self._color_alpha: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None

    @staticmethod
    def _alpha_state(s: Settings, edits: list[AlphaEdit], labels: np.ndarray) -> tuple:
        """Everything that decides which pixels count, in a form that can be
        compared: the cutoff, and the alpha edit of every color (as a number,
        or just one number if they're all the same)."""
        if s.alpha_mode != "transparency":
            return (None, 0)                     # every pixel counts, whatever the rest says
        codes = np.array([e.strength * 1000 + (e.contrast + 100) * 2 + e.invert
                          for e in edits or [NO_ALPHA_EDIT]], dtype=np.int32)
        return (s.alpha_threshold, int(codes[0]) if (codes == codes[0]).all() else codes[labels])

    def would_recount(self, snap: Snapshot) -> bool:
        """Does going to ``snap`` mean looking at every pixel's alpha again?
        (Slow on big images, so the GUI does it in the background.)"""
        new = self._alpha_state(snap.settings, snap.alpha_edits, snap.labels)
        return not (new[0] == self._counted_with[0] and np.array_equal(new[1], self._counted_with[1]))

    def _sync_counts(self) -> None:
        """After an edit: count the pixels again, but only if the cutoff or
        the alpha edit of some color changed. (Moving a color to a channel
        with other alpha edits does that too.)"""
        new = self._alpha_state(self.settings, self.alpha_edits, self.labels)
        if new[0] != self._counted_with[0] or not np.array_equal(new[1], self._counted_with[1]):
            self._update_counts()

    @property
    def alpha_edited(self) -> bool:
        """Is any channel's alpha changed? (The edits are for transparency only.)"""
        return self.settings.alpha_mode == "transparency" and \
            any(e != NO_ALPHA_EDIT for e in self.alpha_edits)

    @property
    def alpha_edits_differ(self) -> bool:
        """Do some channels have other alpha edits than the rest?"""
        return len(set(self.alpha_edits)) > 1

    def alpha_channel(self) -> np.ndarray:
        """(H, W) uint8 alpha as it's written to the mask. The original in
        ``self.rgba`` is never changed."""
        alpha = self.rgba[..., 3]
        if not self.alpha_edited and self.settings.alpha_mode != "ignore":
            return alpha
        return look_up_alpha(self._mask_alpha(), alpha, self.labels, self.inverse)

    def _mask_alpha(self) -> np.ndarray:
        return mask_alpha_table(self.settings.alpha_mode, self.alpha_edits)

    def _view_alpha(self) -> np.ndarray:
        return view_alpha_table(self.settings.alpha_mode, self.alpha_edits)

    def alpha_at_pixel(self, x: int, y: int) -> int:
        """How solid the pixel at (x, y) looks in the views (0-255)."""
        table, alpha = self._view_alpha(), self.rgba[y, x, 3]
        return int(table[alpha] if table.ndim == 1 else table[self.group_at_pixel(x, y), alpha])

    @property
    def is_see_through(self) -> bool:
        """Does any pixel look (partly) transparent?"""
        return looks_see_through(self._view_alpha(), self.alpha_hist)

    @property
    def color_alpha_is_quick(self) -> bool:
        """Will :meth:`color_alpha` answer without a noticeable wait?"""
        return (self._color_alpha is not None or not self.is_see_through
                or self.width * self.height <= 2_000_000)

    def color_alpha(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """For every color: the average, lowest and highest alpha (0-255, with
        the alpha edits) of the pixels that use it.

        One color can appear with many different alphas. Pixels below the
        cutoff are left out, unless the color only has such pixels: textures
        often fill their empty areas with a color, which would otherwise pull
        that color's average down.
        """
        if self._color_alpha is None:
            n = len(self.colors)
            mean = np.full(n, 255.0)
            low, high = np.full(n, 255, dtype=np.uint8), np.full(n, 255, dtype=np.uint8)
            if self.is_see_through:
                shown = look_up_alpha(self._view_alpha(), self.rgba[..., 3],
                                      self.labels, self.inverse).ravel()
                for pixels, colors in ((self.counted_mask, self.counts > 0),
                                       (~self.counted_mask, self.counts == 0)):
                    idx, a = self.inverse[pixels], shown[pixels]
                    total = np.bincount(idx, weights=a, minlength=n)
                    count = np.maximum(1, np.bincount(idx, minlength=n))
                    least, most = np.full(n, 255, dtype=np.uint8), np.zeros(n, dtype=np.uint8)
                    np.minimum.at(least, idx, a)     # (least[idx] = min(...), also for repeats)
                    np.maximum.at(most, idx, a)
                    mean[colors] = (total / count)[colors]
                    low[colors], high[colors] = least[colors], most[colors]
            self._color_alpha = (mean, low, high)
        return self._color_alpha

    def alpha_of(self, idx: np.ndarray) -> tuple[int, int, int]:
        """Average, lowest and highest alpha (0-255) of some colors together."""
        mean, low, high = self.color_alpha()
        average = np.average(mean[idx], weights=np.maximum(1, self.counts[idx]))
        return round(float(average)), int(low[idx].min()), int(high[idx].max())

    @property
    def alpha_hist(self) -> np.ndarray:
        """How many pixels have each alpha value of the original image (256
        entries). Counted once, because the image never changes."""
        if self._alpha_hist is None:
            self._alpha_hist = np.bincount(self.rgba[..., 3].ravel(), minlength=256)
        return self._alpha_hist

    def _iter_neighbor_pairs(self):
        """Yield ``(a, b)`` color-index arrays for neighboring pixel pairs.

        Every pixel is compared with its right and its lower neighbor (that
        covers each neighboring pair exactly once). Pairs where both pixels
        have the *same* color carry no detail and are skipped, as are pairs
        involving a pixel that doesn't count (transparent).

        The image is walked in bands of rows (about ``ROW_CHUNK_PIXELS``
        pixels each), so even a 16k texture never needs more than a band's
        worth of temporary arrays. A ``yield`` makes this a *generator*: the
        caller's ``for`` loop gets one band's pairs at a time.
        """
        h, w = self.height, self.width
        idx = self.inverse.reshape(h, w)
        ok = self.counted_mask.reshape(h, w)
        rows = max(1, ROW_CHUNK_PIXELS // w)
        for r0 in range(0, h, rows):
            r1 = min(h, r0 + rows)
            # One extra row below the band, for the vertical pairs that
            # straddle the band's last row and the next band's first row.
            i, o = idx[r0:min(h, r1 + 1)], ok[r0:min(h, r1 + 1)]
            ib, ob = i[:r1 - r0], o[:r1 - r0]        # the band itself
            for first, second, ok1, ok2 in (
                    (ib[:, :-1], ib[:, 1:], ob[:, :-1], ob[:, 1:]),   # left | right
                    (i[:-1, :], i[1:, :], o[:-1, :], o[1:, :])):      # top / bottom
                sel = ok1 & ok2 & (first != second)
                if sel.any():
                    yield first[sel], second[sel]

    def _touch_pairs(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Which colors are pixel neighbors, and how often, as a pair list.

        Returns ``(a, b, count)`` with ``a < b``: color ``a[i]`` and color
        ``b[i]`` touch ``count[i]`` times. Each pair (a, b) is packed into one
        integer ``a * N + b`` (the same trick as :func:`_pack_rgb`) and
        ``np.unique(..., return_counts=True)`` counts them in one sort.

        For images with few colors this is :meth:`_compact_pairs` (cached).
        Otherwise it's built here on demand, for inspection and tests only:
        on a noisy 8k texture it can hold tens of millions of pairs, so
        grouping and the fidelity numbers accumulate what they need band by
        band instead (:meth:`_touch_matrix`, :meth:`fidelity_report`).
        """
        compact = self._compact_pairs()
        if compact is not None:
            return compact
        n = len(self.colors)
        keys = [np.minimum(a, b).astype(np.int64) * n + np.maximum(a, b)
                for a, b in self._iter_neighbor_pairs()]
        if not keys:
            empty = np.zeros(0, dtype=np.int64)
            return empty, empty, empty
        pairs, count = np.unique(np.concatenate(keys), return_counts=True)
        return pairs // n, pairs % n, count

    def _compact_pairs(self) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        """The touching-color list ``(a, b, count)`` if the image has at most
        ``COMPACT_PAIRS_MAX_COLORS`` colors, else ``None``. Cached.

        With N colors there are at most N*N ordered pairs, so each band's
        pairs can be counted straight into an N*N table with ``np.bincount``
        on ``a * N + b`` (no sorting). Then (a, b) and (b, a) are added
        together and only the pairs that actually occur are kept.
        """
        n = len(self.colors)
        if n > COMPACT_PAIRS_MAX_COLORS:
            return None
        if self._pairs_cache is None:
            table = np.zeros(n * n, dtype=np.int64)
            for a, b in self._iter_neighbor_pairs():
                table += np.bincount(a.astype(np.int64) * n + b, minlength=n * n)
            sq = table.reshape(n, n)
            sym = np.triu(sq + sq.T, k=1)       # a < b, both directions summed
            a, b = np.nonzero(sym)
            self._pairs_cache = (a, b, sym[a, b])
        return self._pairs_cache

    def _touch_matrix(self, cluster_of_color: np.ndarray, m: int, key: tuple) -> np.ndarray:
        """(m, m) symmetric matrix: how often clusters touch.

        ``cluster_of_color`` maps every color index to a cluster 0..m-1.
        Each band's pairs are turned into cluster pairs and counted with
        ``np.bincount`` on the packed key ``ca * m + cb``, which is a tiny
        (m*m) array however many pixels there are. The result is cached under
        ``key`` (it changes only when the clusters or the alpha policy do).
        """
        if self._touch_cache is not None and self._touch_cache[0] == key:
            return self._touch_cache[1]
        counts = np.zeros(m * m, dtype=np.int64)
        compact = self._compact_pairs()
        if compact is not None:                 # few colors: use the pair list
            a, b, count = compact
            keys = cluster_of_color[a].astype(np.int64) * m + cluster_of_color[b]
            counts += np.bincount(keys, weights=count, minlength=m * m).astype(np.int64)
        else:                                   # many colors: walk the pixels
            for a, b in self._iter_neighbor_pairs():
                ca = cluster_of_color[a].astype(np.int64)
                counts += np.bincount(ca * m + cluster_of_color[b], minlength=m * m)
        touch = counts.reshape(m, m).astype(np.float64)
        touch = touch + touch.T              # (a, b) and (b, a) are the same pair
        self._touch_cache = (key, touch)
        return touch

    def set_alpha_options(self, alpha_threshold: int | None = None,
                          mode: str | None = None) -> None:
        """Change the cutoff or what the alpha means (``None`` = keep).
        Groups are kept; coverage numbers update."""
        changes = {"alpha_threshold": alpha_threshold, "alpha_mode": mode}
        # `replace` makes a changed copy, so a bad value leaves the settings as they were.
        new = replace(self.settings, **{k: v for k, v in changes.items() if v is not None})
        new.validate()
        self.settings = new
        self._sync_counts()

    def set_alpha_edit(self, groups: list[int] | None = None, strength: int | None = None,
                       contrast: int | None = None, invert: bool | None = None) -> None:
        """Change the alpha edits of ``groups`` (``None`` = all of them).

        Only the values that are given change. So after
        ``set_alpha_edit([0, 1], strength=50)`` both groups have strength 50,
        and each still has its own contrast.
        """
        given = {k: v for k, v in (("strength", strength), ("contrast", contrast),
                                   ("invert", invert)) if v is not None}
        new = list(self.alpha_edits)
        for g in range(self.num_groups) if groups is None else groups:
            new[g] = replace(new[g], **given)
            new[g].validate()                    # (raises before anything has changed)
        self.alpha_edits = new
        self._sync_counts()

    # -- grouping -----------------------------------------------------------

    @property
    def num_groups(self) -> int:
        return len(self.group_slot)

    def auto_group(self, k: int | None = None, detail_balance: float | None = None) -> None:
        """Suggest groups (detail-aware) and assign slots automatically.

        Only colors used by counted pixels steer the grouping. Colors that
        appear only in transparent pixels are then attached to their nearest
        group, so they still get a sensible slot (useful for mip-map edges).

        Args:
            k: Number of groups; ``None`` keeps ``settings.k``.
            detail_balance: Detail vs. accuracy trade-off; ``None`` keeps
                ``settings.detail_balance``.
        """
        if k is not None:
            self.settings.k = int(k)
        if detail_balance is not None:
            self.settings.detail_balance = float(detail_balance)
        self.settings.validate()

        # The groups are about to be replaced. Alpha edits that all of them
        # share are kept; if they differ, there's no telling which new group
        # should get which, so they're reset.
        edit = self.alpha_edits[0] if len(set(self.alpha_edits)) == 1 else NO_ALPHA_EDIT
        self.alpha_edits = [edit] * self.num_groups
        self._sync_counts()

        active = self.counts > 0
        if not active.any():                 # fully transparent image
            active = np.ones(len(self.colors), dtype=bool)
        idx = np.flatnonzero(active)
        sub = self._detail_aware_labels(idx)
        g = int(sub.max()) + 1
        centers = np.array([self._weighted_lab_mean(idx[sub == i]) for i in range(g)])
        self.labels = _nearest(self.colors_lab, centers)
        self.labels[idx] = sub              # keep the exact grouping for active colors
        self.group_slot = assign_slots(np.array([self._rep_lab(i) for i in range(g)]))
        self.output_colors = [None] * g      # new groups: picked colors no longer apply
        self.output_alpha = [255] * g
        self.alpha_edits = [edit] * g
        self.order = list(range(g))

    def _detail_aware_labels(self, idx: np.ndarray) -> np.ndarray:
        """Group the colors ``idx`` (indices into ``self.colors``) with
        :func:`touch_aware_merge`; return one label per entry of ``idx``.

        Big images can have tens of thousands of distinct colors, and
        comparing every pair would need billions of numbers. So when there
        are more than ``PRE_REDUCE_COLORS`` colors we first squeeze them into
        that many small clusters with k-means. Those clusters are so fine
        (256 of them) that they don't erase visible detail themselves; the
        touch-aware merge then decides how to get from 256 down to k.
        """
        lab = self.colors_lab[idx]
        w = self.counts[idx].astype(np.float64)
        if w.sum() <= 0:                     # fully transparent: count colors equally
            w = np.ones(len(idx))
        if len(idx) > PRE_REDUCE_COLORS:
            # The pre-reduce only depends on the colors, their counts and the
            # seed, not on k or detail_balance. Caching it makes re-grouping
            # (e.g. dragging the GUI's Detail slider) almost instant.
            if self._pre_reduce is None or self._pre_reduce[0] != self.settings.seed:
                self._pre_reduce = (self.settings.seed,
                                    _cluster(lab, w, PRE_REDUCE_COLORS, self.settings.seed))
            pre = self._pre_reduce[1]
        else:
            pre = np.arange(len(idx))        # every color is its own cluster
        m = int(pre.max()) + 1

        # Each cluster's pixel count and weighted mean Lab color.
        cl_w = np.bincount(pre, weights=w, minlength=m)
        cl_lab = np.stack([np.bincount(pre, weights=w * lab[:, d], minlength=m)
                           for d in range(3)], axis=1) / np.maximum(cl_w, 1e-12)[:, None]

        # Cluster-level touch matrix. Every color gets a cluster number;
        # inactive colors (only in transparent pixels) never appear in a
        # counted pair, so their 0 is never used.
        cluster_of_color = np.zeros(len(self.colors), dtype=np.int64)
        cluster_of_color[idx] = pre
        key = (self.settings.seed, len(idx), m)
        touch = self._touch_matrix(cluster_of_color, m, key)

        merged = touch_aware_merge(cl_lab, cl_w, touch, self.settings.k,
                                   self.settings.detail_balance)
        return merged[pre]

    def fidelity_report(self) -> dict[str, float]:
        """How faithful the reconstruction is to the original, as numbers.

        - ``mean_delta_e`` / ``p95_delta_e``: per-pixel color error (Lab ΔE)
          between the original and the reconstruction, averaged / the value
          95% of pixels stay under. Below ~1 is invisible side by side.
        - ``detail_kept``: of all neighboring pixel pairs that differ in the
          original, the fraction that still differ in the reconstruction.
          This is "how much of the detail survived" (0..1).
        - ``contrast_kept``: the total color difference across those
          neighbors after vs. before (≈1 = same overall contrast; it can go
          a bit above 1 if group colors end up further apart).

        Raises:
            ValueError: if no groups exist yet (call :meth:`auto_group`).
        """
        if not self.group_slot:
            raise ValueError("No channels yet.")
        rep_lab = palette.srgb_to_lab(np.array(
            [self.representative_rgb(g) for g in range(self.num_groups)], dtype=np.uint8))
        w = self.counts.astype(np.float64)
        err = np.sqrt(((self.colors_lab - rep_lab[self.labels]) ** 2).sum(axis=1))
        if w.sum() > 0:
            mean_err = float((err * w).sum() / w.sum())
            # Weighted 95th percentile: sort errors, walk the cumulative weight.
            order = np.argsort(err)
            cum = np.cumsum(w[order])
            i95 = min(int(np.searchsorted(cum, 0.95 * cum[-1])), len(order) - 1)
            p95 = float(err[order][i95])
        else:
            mean_err = p95 = 0.0

        # Neighbor pairs: from the compact pair list when the image has few
        # colors, else by walking the pixels band by band. The "before" side
        # (how many differing pairs, and their total contrast in the
        # original) doesn't depend on the grouping, so it's computed once and
        # cached; later calls only add up the "after" side.
        g = self.num_groups
        group_dist = np.sqrt(_sq_dists(rep_lab, rep_lab)).ravel()   # (G*G,) lookup
        labels = self.labels.astype(np.int32)       # smaller = faster lookups
        need_base = self._fidelity_base is None
        pairs = kept = 0
        before_sum = after_sum = 0.0
        compact = self._compact_pairs()
        if compact is not None:
            a, b, count = compact
            key = labels[a] * g + labels[b]
            kept = int(count[labels[a] != labels[b]].sum())
            after_sum = float((count * group_dist[key]).sum())
            if need_base:
                pairs = int(count.sum())
                d = self.colors_lab[a] - self.colors_lab[b]
                before_sum = float((count * np.sqrt(np.einsum("ij,ij->i", d, d))).sum())
        else:
            lab32 = self.colors_lab.astype(np.float32) if need_base else None
            for a, b in self._iter_neighbor_pairs():
                la, lb = labels[a], labels[b]
                kept += int(np.count_nonzero(la != lb))
                after_sum += float(group_dist[la * g + lb].sum())
                if lab32 is not None:
                    pairs += len(a)
                    d = lab32[a] - lab32[b]
                    before_sum += float(np.sqrt(np.einsum("ij,ij->i", d, d)).sum(dtype=np.float64))
        if need_base:
            self._fidelity_base = (pairs, before_sum)
        assert self._fidelity_base is not None
        pairs, before_sum = self._fidelity_base
        if pairs == 0:                       # flat image: nothing to lose
            detail_kept = contrast_kept = 1.0
        else:
            detail_kept = kept / pairs
            contrast_kept = after_sum / before_sum if before_sum > 0 else 1.0
        return {"mean_delta_e": round(mean_err, 3), "p95_delta_e": round(p95, 3),
                "detail_kept": round(detail_kept, 4), "contrast_kept": round(contrast_kept, 4)}

    @property
    def fidelity_is_quick(self) -> bool:
        """Will :meth:`fidelity_report` answer without a noticeable wait?
        (Small image, or the list of touching colors is already there.)"""
        return self._pairs_cache is not None or self.width * self.height <= 500_000

    def detached(self) -> "ColorMapProject":
        """A light copy for a background job to read while the user keeps
        editing this one. The big pixel arrays are shared (nothing ever
        changes them); what edits change is copied."""
        other = copy.copy(self)
        other.restore(self.snapshot())
        return other

    def adopt_caches(self, other: "ColorMapProject") -> None:
        """Take over what a :meth:`detached` copy worked out about the pixels,
        unless the alpha settings changed meanwhile."""
        if other.counted_mask is self.counted_mask:
            self._fidelity_base = other._fidelity_base
            self._pairs_cache = other._pairs_cache
            self._color_alpha = other._color_alpha

    def fidelity_text(self) -> str:
        """:meth:`fidelity_report` as one short line (ASCII only, so it prints
        on any Windows console)."""
        f = self.fidelity_report()
        return (f"detail kept {f['detail_kept']:.1%}, contrast {f['contrast_kept']:.1%}, "
                f"color error dE {f['mean_delta_e']:.2f} (95% under {f['p95_delta_e']:.2f})")

    def _weighted_lab_mean(self, members: np.ndarray) -> np.ndarray:
        w = self.counts[members].astype(np.float64)
        if w.sum() <= 0:
            w = np.ones(len(members))
        return (self.colors_lab[members] * w[:, None]).sum(axis=0) / w.sum()

    def group_members(self, g: int) -> np.ndarray:
        """Indices of colors in group ``g``, most-used first."""
        members = np.flatnonzero(self.labels == g)
        return members[np.argsort(-self.counts[members], kind="stable")]

    def representative_rgb(self, g: int) -> palette.RGB:
        """The group's color for the material parameter.

        It's the pixel-weighted average of the member colors, computed in
        *linear* space (averaging gamma-encoded sRGB values would come out
        too dark), then converted back to sRGB.

        Typing note: ``tuple(<generator>)`` has type ``tuple[int, ...]`` -
        "a tuple of ints of *unknown length*" - because the checker can't
        count how many items a generator yields. Unpacking into exactly three
        names (``r, g, b = ...``) proves there are three, so we can return
        a ``tuple[int, int, int]``. ``int(...)`` also converts numpy's
        ``uint8`` scalars to plain Python ints, which json.dumps needs.
        """
        members = np.flatnonzero(self.labels == g)
        if len(members) == 0:
            return (0, 0, 0)
        w = self.counts[members].astype(np.float64)
        if w.sum() <= 0:
            w = np.ones(len(members))
        lin = self._colors_linear[members]
        mean = (lin * w[:, None]).sum(axis=0) / w.sum()
        r, g_, b = (int(v) for v in palette.linear_to_srgb(mean))  # g_: `g` is the group arg
        return (r, g_, b)

    def output_rgb(self, g: int) -> palette.RGB:
        """The color group ``g`` gets in the material: the one the user
        picked, or else :meth:`representative_rgb`."""
        return self.output_colors[g] or self.representative_rgb(g)

    def output_rgba(self, g: int) -> palette.RGBA:
        """:meth:`output_rgb` plus how solid the color is (255 = fully)."""
        return (*self.output_rgb(g), self.output_alpha[g])

    def is_color_edited(self, g: int) -> bool:
        return self.output_colors[g] is not None

    def is_output_edited(self, g: int) -> bool:
        """Did the user change the group's color or its opacity?"""
        return self.is_color_edited(g) or self.output_alpha[g] != 255

    def reset_output(self, g: int) -> None:
        """Back to the original color, fully solid."""
        self.output_colors[g], self.output_alpha[g] = None, 255

    def set_output_alpha(self, g: int, alpha: int) -> None:
        """Set how solid the output color of group ``g`` is, 0-255."""
        self.output_alpha[g] = max(0, min(255, int(alpha)))

    def set_output_color(self, g: int, rgb: palette.RGB | None) -> None:
        """Pick the output color of group ``g`` (``None`` = back to the original)."""
        if rgb is not None:
            r, g_, b = (max(0, min(255, int(v))) for v in rgb)
            rgb = (r, g_, b)
        self.output_colors[g] = rgb

    def _rep_lab(self, g: int) -> np.ndarray:
        return palette.srgb_to_lab(np.array(self.representative_rgb(g), dtype=np.uint8))

    def group_info(self, g: int) -> GroupInfo:
        members = self.group_members(g)
        px = int(self.counts[members].sum())
        return GroupInfo(
            index=g, slot=self.group_slot[g], rep_rgb=self.representative_rgb(g),
            pixel_count=px,
            coverage=px / self.total_counted if self.total_counted else 0.0,
            member_idx=members,
        )

    def groups(self) -> list[GroupInfo]:
        return [self.group_info(g) for g in range(self.num_groups)]

    # -- manual edits -------------------------------------------------------

    def move_group(self, g: int, place: int) -> None:
        """Show group ``g`` at position ``place`` (0 = first). This changes
        only :attr:`order`, so nothing that's exported."""
        self.order.remove(g)
        self.order.insert(max(0, place), g)

    def set_slot(self, g: int, slot: str) -> None:
        """Move group ``g`` to ``slot``. If another group had it, they swap."""
        if slot not in palette.SLOT_KEYS:
            raise ValueError(f"Unknown slot {slot!r}")
        if slot in self.group_slot:
            other = self.group_slot.index(slot)
            self.group_slot[other] = self.group_slot[g]
        self.group_slot[g] = slot

    def merge_groups(self, src: int, dst: int) -> None:
        """Move every color of group ``src`` into group ``dst``, then delete ``src``."""
        if src == dst:
            return
        self.merge_many([dst, src])

    def merge_many(self, groups: list[int]) -> int:
        """Merge all ``groups`` into the first one; return its index afterwards."""
        dst, rest = groups[0], sorted(set(groups[1:]) - {groups[0]}, reverse=True)
        self.labels[np.isin(self.labels, rest)] = dst
        for g in rest:                       # highest first, so lower numbers stay valid
            self._remove_group(g)
        self._sync_counts()
        return dst - sum(g < dst for g in rest)

    def move_color(self, color_index: int, dst: int) -> None:
        """Move a single color into group ``dst``. Empties are removed."""
        self.move_colors([color_index], dst)

    def move_colors(self, color_indices, dst: int) -> int:
        """Move several colors into group ``dst``; groups left empty are
        removed. Returns the index ``dst`` has afterwards."""
        idx = np.atleast_1d(np.asarray(color_indices, dtype=np.int64))
        touched = set(self.labels[idx].tolist()) - {dst}
        self.labels[idx] = dst
        empty = [g for g in touched if not np.any(self.labels == g)]
        for g in sorted(empty, reverse=True):
            self._remove_group(g)
        self._sync_counts()
        return dst - sum(g < dst for g in empty)

    def split_group(self, g: int) -> int:
        """Split group ``g`` in two with k-means (k=2). Returns the new group's index.

        The new group takes the free slot closest to its color.

        Raises:
            ValueError: if all 8 slots are already used, or the group has
                only one color.
        """
        if self.num_groups >= MAX_GROUPS:
            raise ValueError("All 8 channels are in use: merge two channels first.")
        members = np.flatnonzero(self.labels == g)
        if len(members) < 2:
            raise ValueError("This channel has only one color; it can't be split.")
        sub = weighted_kmeans(self.colors_lab[members], self.counts[members], 2,
                              seed=self.settings.seed)
        if sub.max() == 0:
            raise ValueError("This channel's colors are too uniform to split.")
        new = self.num_groups
        self.labels[members[sub == 1]] = new   # label 1 = the smaller half
        self._add_group(new, self.alpha_edits[g])
        self.move_group(new, self.order.index(g) + 1)      # right below the one it came from
        return new

    def _add_group(self, g: int, alpha_edit: AlphaEdit) -> None:
        """Register the new group ``g`` (its colors are already labeled),
        giving it the free slot closest to its color."""
        self.alpha_edits.append(alpha_edit)
        self._sync_counts()
        free = [s for s in palette.SLOT_KEYS if s not in self.group_slot]
        corner_lab = palette.srgb_to_lab(np.array([palette.SLOT_RGB[s] for s in free], dtype=np.uint8))
        best = int(np.argmin(_sq_dists(self._rep_lab(g)[None, :], corner_lab)[0]))
        self.group_slot.append(free[best])
        self.output_colors.append(None)
        self.output_alpha.append(255)
        self.order.append(g)

    def new_group_from_colors(self, color_indices) -> int:
        """Pull the given colors out into a brand-new group; return its index.

        The new group takes the free slot closest to its color. Groups left
        empty by the move are removed (which can shift indices, so the
        returned index is looked up *after* cleanup).

        Raises:
            ValueError: if all 8 slots are already in use.
        """
        idx = np.atleast_1d(np.asarray(color_indices, dtype=np.int64))
        # Keep the alpha edits if the colors all had the same ones.
        edits = {self.alpha_edits[g] for g in np.unique(self.labels[idx])}
        edit = edits.pop() if len(edits) == 1 else NO_ALPHA_EDIT
        labels = self.labels.copy()
        labels[idx] = MAX_GROUPS             # a number no group has
        emptied = [g for g in range(self.num_groups) if not np.any(labels == g)]
        # A group that loses all its colors frees its slot, so that can be
        # enough even when all 8 are in use.
        if self.num_groups - len(emptied) >= MAX_GROUPS:
            raise ValueError("All 8 channels are in use: merge two channels first.")
        self.labels = labels
        # Highest index first, so lower indices stay valid. This also shifts
        # our placeholder number down, so it's set again afterwards.
        for g in sorted(emptied, reverse=True):
            self._remove_group(g)
        new = self.num_groups
        self.labels[idx] = new
        self._add_group(new, edit)
        return new

    def snapshot(self) -> Snapshot:
        """A copy of the editable state, for the GUI's undo stack."""
        return Snapshot(self.labels.copy(), list(self.group_slot), list(self.output_colors),
                        list(self.output_alpha), list(self.alpha_edits), list(self.order),
                        replace(self.settings))

    def restore(self, snap: Snapshot) -> None:
        """Go back to a :meth:`snapshot`. The export file type isn't an edit
        of the image, so it stays as it is now."""
        self.labels, self.group_slot = snap.labels.copy(), list(snap.group_slot)
        self.output_colors, self.output_alpha = list(snap.output_colors), list(snap.output_alpha)
        self.alpha_edits, self.order = list(snap.alpha_edits), list(snap.order)
        self.settings = replace(snap.settings, image_format=self.settings.image_format)
        self._sync_counts()

    def _remove_group(self, g: int) -> None:
        """Delete an (already empty) group and shift higher group numbers down."""
        self.group_slot.pop(g)
        self.output_colors.pop(g)
        self.output_alpha.pop(g)
        self.alpha_edits.pop(g)
        self.order = [other - (other > g) for other in self.order if other != g]
        self.labels[self.labels > g] -= 1

    def group_at_pixel(self, x: int, y: int) -> int:
        """Which group the pixel at (x, y) belongs to (used by click-to-select)."""
        return int(self.labels[self.color_at_pixel(x, y)])

    # -- finding colors -----------------------------------------------------

    def color_at_pixel(self, x: int, y: int) -> int:
        """Index of the original color of the pixel at (x, y)."""
        return int(self.inverse[y * self.width + x])

    def similar_colors(self, color_index: int, tolerance: float) -> np.ndarray:
        """Indices of all colors within ``tolerance`` of the given one.

        The distance is Lab delta-E: about 1 is a difference you can just
        see side by side, 10 is clearly a different shade.
        """
        diff = self.colors_lab - self.colors_lab[color_index]
        return np.flatnonzero((diff ** 2).sum(axis=1) <= tolerance ** 2)

    def colors_in_box(self, x0: int, y0: int, x1: int, y1: int) -> np.ndarray:
        """Indices of the colors inside a rectangle of pixels (corners
        included, any order). Transparent pixels are skipped, unless the
        whole rectangle is transparent."""
        x0, x1 = sorted((max(0, min(self.width - 1, x0)), max(0, min(self.width - 1, x1))))
        y0, y1 = sorted((max(0, min(self.height - 1, y0)), max(0, min(self.height - 1, y1))))
        part = np.s_[y0:y1 + 1, x0:x1 + 1]
        idx = self.inverse.reshape(self.height, self.width)[part]
        ok = self.counted_mask.reshape(self.height, self.width)[part]
        return np.unique(idx[ok] if ok.any() else idx)

    def shades(self, g: int, limit: int = 24) -> list[np.ndarray]:
        """Group ``g``'s colors bundled into at most ``limit`` *shades* of
        near-identical colors, for display (the mapping isn't touched).

        Lab space is divided into small cubes; colors in the same cube are
        one shade. If that gives too many shades, the cubes grow until they
        fit. Every round works on the previous round's shades instead of on
        all colors again, so even 100,000 colors take only a moment.

        Returns arrays of color indices. Each starts with its most used
        color; the shades themselves are sorted by pixel count.
        """
        members = self.group_members(g)          # most used first
        if len(members) <= limit:
            return [members[i:i + 1] for i in range(len(members))]
        shade = np.arange(len(members))          # each color's shade number
        centers = self.colors_lab[members]       # each shade's most used color
        size = 1.5                               # delta-E: barely visible
        while len(centers) > limit:
            cell = np.floor(centers / size).astype(np.int64) + 1000
            key = (cell[:, 0] * 4096 + cell[:, 1]) * 4096 + cell[:, 2]
            # return_index gives the first (= most used) entry of each cube.
            _, first, of = np.unique(key, return_index=True, return_inverse=True)
            # Number the cubes by that entry, to keep "most used first".
            order = np.argsort(first)
            rank = np.empty(len(order), dtype=np.int64)
            rank[order] = np.arange(len(order))
            shade, centers = rank[of.ravel()][shade], centers[first[order]]
            size *= 1.3
        by_shade = np.argsort(shade, kind="stable")      # stable: keeps "most used first"
        parts = np.split(members[by_shade], np.cumsum(np.bincount(shade))[:-1])
        return sorted(parts, key=lambda p: -int(self.counts[p].sum()))

    def color_index_of(self, rgb) -> int | None:
        """Index of an exact RGB color in ``self.colors``, or None if absent.

        ``np.searchsorted`` does a binary search in the sorted packed colors.
        """
        key = _pack_rgb(np.array(rgb, dtype=np.uint8))
        i = int(np.searchsorted(self._packed_colors, key))
        if i < len(self._packed_colors) and self._packed_colors[i] == key:
            return i
        return None

    # -- rendering ----------------------------------------------------------

    def _render(self, lut_rgb: np.ndarray, alpha_table: np.ndarray,
                opacity: list[int] | None = None) -> Image.Image:
        """Build an image by looking up each pixel's group in ``lut_rgb``.

        ``lut_rgb[self.labels]`` gives a color per *unique color*; indexing
        that with ``self.inverse`` expands it to every *pixel*. Two lookups
        and a reshape replace a loop over millions of pixels.

        The alpha is the image's own, looked up in ``alpha_table`` (see
        :func:`look_up_alpha`). With
        ``opacity`` (0-255 per group) it's also multiplied by its group's.
        """
        per_color = lut_rgb[self.labels]
        out = np.empty((self.height, self.width, 4), dtype=np.uint8)
        # Fill the output in place (no full-size temporaries to glue together).
        out[..., :3] = per_color[self.inverse].reshape(self.height, self.width, 3)
        out[..., 3] = look_up_alpha(alpha_table, self.rgba[..., 3], self.labels, self.inverse)
        if opacity is not None and min(opacity, default=255) < 255:
            out[..., 3] = fade_table(opacity)[self.labels[self.inverse].reshape(self.height, self.width),
                                              out[..., 3]]
        return Image.fromarray(out, "RGBA")

    def render_mask(self, with_opacity: bool = False) -> Image.Image:
        """The 8-color mask: every pixel is exactly one RGBCMYWK corner color.
        ``with_opacity`` also writes the groups' opacity into its alpha (only
        if the alpha means transparency: other data must stay as it is)."""
        lut = np.array([palette.SLOT_RGB[s] for s in self.group_slot], dtype=np.uint8)
        fade = with_opacity and self.settings.alpha_mode == "transparency"
        return self._render(lut, self._mask_alpha(), self.output_alpha if fade else None)

    def render_reconstruction(self) -> Image.Image:
        """Preview of the result in Unreal: the mask recolored with each group's
        output color, i.e. what you get after pasting the hex values."""
        lut = np.array([self.output_rgb(g) for g in range(self.num_groups)], dtype=np.uint8)
        return self._render(lut, self._view_alpha(), self.output_alpha)

    # -- export -------------------------------------------------------------

    def colors_report(self, mask_file: str | None = None) -> dict:
        """Everything you need to set up the material instance, as a dict.

        One entry per slot (all 8, unused ones flagged), with the parameter
        name, the hex to paste, linear floats, coverage and every original
        color that was merged into it. ``mask_file`` (the exported mask's file
        name) is included when given, so the report says which file it
        belongs to.
        """
        by_slot = {s: g for g, s in enumerate(self.group_slot)}
        slots = []
        for key in palette.SLOT_KEYS:
            entry = {
                "slot": key,
                "name": palette.SLOT_NAMES[key],
                "parameter": palette.SLOT_PARAM[key],
                "mask_color": palette.rgb_to_hex(palette.SLOT_RGB[key]),
                "used": key in by_slot,
            }
            if key in by_slot:
                info = self.group_info(by_slot[key])
                rgb = self.output_rgb(by_slot[key])
                lin = palette.srgb_to_linear(np.array(rgb))
                entry.update({
                    "hex": palette.rgb_to_hex(rgb),
                    "original_hex": palette.rgb_to_hex(info.rep_rgb),
                    "edited": self.is_color_edited(by_slot[key]),
                    "alpha": self.output_alpha[by_slot[key]],
                    "alpha_edits": asdict(self.alpha_edits[by_slot[key]]),
                    "srgb": list(rgb),
                    "linear": [round(float(v), 6) for v in lin],
                    "pixels": info.pixel_count,
                    "coverage_percent": round(info.coverage * 100, 3),
                    "original_colors": [
                        {"hex": palette.rgb_to_hex(self.colors[i]), "pixels": int(self.counts[i])}
                        for i in info.member_idx
                    ],
                })
            slots.append(entry)
        return {
            "format": FORMAT,
            "tool": "color-mapper",
            "version": __version__,
            "source": self.source_path.name if self.source_path else None,
            "size": [self.width, self.height],
            "mask_file": mask_file,
            "settings": self.settings.to_dict(),
            "fidelity": self.fidelity_report() if self.group_slot else None,
            "slots": slots,
        }

    def colors_text(self, max_members: int = 16, mask_file: str | None = None) -> str:
        """A human-friendly version of :meth:`colors_report` for a .txt file."""
        rep = self.colors_report(mask_file)
        lines = [
            f"Color Mapper {rep['version']}  -  source: {rep['source']}  ({rep['size'][0]}x{rep['size'][1]})",
        ]
        if mask_file:
            lines.append(f"Mask: {mask_file}")
        lines.append("Paste each hex into the matching material-instance parameter (color picker > Hex sRGB).")
        if rep["fidelity"]:
            lines.append(f"Fidelity: {self.fidelity_text()}")
        lines.append("")
        for s in rep["slots"]:
            if not s["used"]:
                lines.append(f"{s['parameter']:<13} (unused)")
                continue
            solid = s["alpha"] == 255
            code = palette.color_code(palette.hex_to_rgb(s["hex"]), s["alpha"], "#hex")
            lines.append(f"{s['parameter']:<13} {code}   coverage {s['coverage_percent']:6.2f}%   "
                         f"linear ({s['linear'][0]:.4f}, {s['linear'][1]:.4f}, {s['linear'][2]:.4f}"
                         + (")" if solid else f", alpha {s['alpha'] / 255:.4f})")
                         + (f"   (edited, original #{s['original_hex']})" if s["edited"] else ""))
            members = s["original_colors"]
            shown = ", ".join("#" + m["hex"] for m in members[:max_members])
            more = f"  (+{len(members) - max_members} more in the JSON)" if len(members) > max_members else ""
            lines.append(f"{'':13} original colors: {shown}{more}")
        return "\n".join(lines) + "\n"

    def export(self, out_dir: str | Path, stem: str | None = None,
               save_project: bool = True, save_reconstruction: bool = False,
               image_format: str | None = None, tga_rle: bool = False,
               save_mask: bool = True, save_text: bool = True,
               save_json: bool = True, names: dict[str, str] | None = None,
               opacity_in_mask: bool = False) -> dict[str, Path]:
        """Write the chosen output files and return their paths.

        Files: ``<stem>_mask.<ext>``, ``<stem>_colors.json``, ``<stem>_colors.txt``,
        ``<stem>_reconstruction.<ext>`` and ``<stem>.cmap`` (the project).

        Args:
            save_mask, save_text, save_json, save_reconstruction, save_project:
                Which files to write. The keys of the returned dict are
                "mask", "colors_txt", "colors_json", "reconstruction" and
                "project".
            image_format: "png", "tga", "bmp" or "tiff" (see
                :data:`IMAGE_FORMATS`). ``None`` uses ``settings.image_format``;
                a value given here is also stored there, so the project file
                remembers it.
            tga_rle: Compress TGA files with run-length encoding (smaller,
                still lossless). Off by default: uncompressed TGA is the most
                widely supported.

            names: Other file names, without their ending, by the same keys.
                Files that aren't in it keep their normal name.
            opacity_in_mask: See :meth:`render_mask`.

        Raises:
            ValueError: unknown format, BMP with transparency (see
                :func:`save_image`), or a name that can't be used (see
                :meth:`export_paths`). Nothing is written in that case.
        """
        if image_format is not None:
            fmt = image_format.lower()
            if fmt not in IMAGE_FORMATS:     # check before touching settings
                raise ValueError(f"image_format must be one of {', '.join(IMAGE_FORMATS)}, "
                                 f"got {image_format!r}")
            self.settings.image_format = fmt
        fmt = self.settings.image_format
        files = {k for k, on in (("mask", save_mask), ("colors_json", save_json),
                                 ("colors_txt", save_text), ("reconstruction", save_reconstruction),
                                 ("project", save_project)) if on}
        every = self.export_paths(out_dir, fmt, names, stem, files)
        paths = {k: path for k, path in every.items() if k in files}
        mask_file = every["mask"].name       # (the reports name it even if it isn't written now)
        # Fail before anything is written. Only BMP can fail, so only then both
        # images are drawn up front.
        if fmt == "bmp":
            if save_mask:
                _check_format_can_store(self.render_mask(opacity_in_mask), fmt)
            if save_reconstruction:
                _check_format_can_store(self.render_reconstruction(), fmt)

        Path(out_dir).mkdir(parents=True, exist_ok=True)
        if save_mask:
            save_image(self.render_mask(opacity_in_mask), paths["mask"], fmt, tga_rle=tga_rle)
        if save_json:
            paths["colors_json"].write_text(json.dumps(self.colors_report(mask_file), indent=2),
                                            encoding="utf-8")
        if save_text:
            paths["colors_txt"].write_text(self.colors_text(mask_file=mask_file), encoding="utf-8")
        if save_reconstruction:
            save_image(self.render_reconstruction(), paths["reconstruction"], fmt, tga_rle=tga_rle)
        if save_project:
            self.save_project(paths["project"])
        return paths

    def default_names(self, stem: str | None = None) -> dict[str, str]:
        """What exported files are called unless told otherwise, without their endings."""
        stem = stem or (self.source_path.stem if self.source_path else "image")
        return {"mask": f"{stem}_mask", "colors_json": f"{stem}_colors",
                "colors_txt": f"{stem}_colors", "reconstruction": f"{stem}_reconstruction",
                "project": stem}

    def export_paths(self, out_dir: str | Path, image_format: str,
                     names: dict[str, str] | None = None, stem: str | None = None,
                     files: set[str] | None = None) -> dict[str, Path]:
        """Where :meth:`export` writes each kind of file.

        Raises:
            ValueError: one of ``files`` (default: all) has a name that's empty
                or not allowed, two have the same, or one would overwrite the
                texture itself.
        """
        ext = IMAGE_FORMATS[image_format][0]
        endings = {"mask": ext, "colors_json": ".json", "colors_txt": ".txt",
                   "reconstruction": ext, "project": PROJECT_SUFFIX}
        chosen = {**self.default_names(stem), **(names or {})}
        paths = {k: Path(out_dir) / (chosen[k].strip() + end) for k, end in endings.items()}
        source = self.source_path.resolve() if self.source_path else None
        taken: set[str] = set()
        for key in (k for k in paths if files is None or k in files):
            name = chosen[key].strip()
            if not name:
                raise ValueError("Every file needs a name.")
            if problem := bad_file_name(name):
                raise ValueError(problem)
            path = paths[key]
            if path.name.lower() in taken:       # (Windows ignores upper and lower case)
                raise ValueError(f"Two files are called {path.name}.")
            taken.add(path.name.lower())
            if source is not None and str(path.resolve()).lower() == str(source).lower():
                raise ValueError(f"{path.name} is your original texture. Choose another name.")
        return paths

    # -- project files (save / re-apply manual edits) -----------------------

    def project_dict(self, texture: str | None = None) -> dict:
        """The editable mapping as plain JSON-friendly data: the
        "project.json" of a .cmap. ``texture`` is the texture's file name in it."""
        return {
            "format": FORMAT,
            "tool": "color-mapper",
            "version": __version__,
            "texture": texture or (self.source_path.name if self.source_path else None),
            "settings": self.settings.to_dict(),
            "channels": [
                {"slot": slot,
                 # The color picked by the user (null = not edited), and the original.
                 "output_hex": palette.rgb_to_hex(self.output_rgb(g)) if self.is_color_edited(g) else None,
                 "original_hex": palette.rgb_to_hex(self.representative_rgb(g)),
                 "output_alpha": self.output_alpha[g],
                 "alpha_edits": asdict(self.alpha_edits[g]),
                 "position": self.order.index(g),      # where the editor shows it
                 "colors": [palette.rgb_to_hex(self.colors[i]) for i in self.group_members(g)]}
                for g, slot in enumerate(self.group_slot)
            ],
        }

    def save_project(self, path: str | Path) -> None:
        """Write a .cmap: the project and the texture's own file.

        If the texture's file changed or is gone since it was opened, the
        image as the app has it goes in instead, as a PNG. Only the file's
        name is stored, not its folder.

        It's written to a temporary file first and then put in place, so a
        failed save never leaves a broken project behind.
        """
        path = Path(path)
        raw = self.texture.read() if self.texture is not None else None
        if raw is not None and self.texture is not None:
            name = self.texture.name
        else:
            name = (self.source_path.stem if self.source_path else "texture") + ".png"
            buffer = io.BytesIO()
            Image.fromarray(self.rgba, "RGBA").save(buffer, "PNG")
            raw = buffer.getvalue()
        # Compressed images are stored as they are: zipping them again only costs time.
        packed = Path(name).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp")
        temp = path.with_name(path.name + ".tmp")
        try:
            with zipfile.ZipFile(temp, "w") as z:
                z.writestr(PROJECT_MEMBER, json.dumps(self.project_dict(name), indent=1),
                           compress_type=zipfile.ZIP_DEFLATED)
                z.writestr(TEXTURE_FOLDER + name, raw,
                           compress_type=zipfile.ZIP_DEFLATED if packed else zipfile.ZIP_STORED)
            os.replace(temp, path)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
        # From now on the texture can also come from here, if the original moves.
        self.texture = TextureFile.at(path, name, TEXTURE_FOLDER + name)

    def apply_project(self, data: dict | str | Path, apply_settings: bool = True) -> int:
        """Re-apply a saved mapping (from :meth:`project_dict`) to this image.

        Colors listed in the project go to their saved group. Colors the
        project doesn't know (e.g. a slightly different texture variant) go to
        the group of the *closest known color* in Lab.

        Returns:
            How many of this image's colors were not in the project file.
        """
        # Typing note: `data` is declared as `dict | str | Path`. Re-assigning
        # it inside an `if` doesn't change its *declared* type, so later lines
        # would still look like `data["groups"]` on a str/Path. A new variable
        # with its own annotation gives the checker (and the reader) one clear
        # type from here on.
        project: dict = check_format(data, "The project") if isinstance(data, dict) else \
            read_project(data)
        if apply_settings and "settings" in project:
            self.settings = Settings.from_dict(project["settings"])
            self.settings.validate()

        groups = project.get("channels", project.get("groups"))   # ("groups" before 1.0)
        if not isinstance(groups, list):
            raise ProjectError("The project has no channels.")
        if not groups or len(groups) > MAX_GROUPS:
            raise ValueError("Project must contain 1-8 channels.")
        alpha_edits = [_read_alpha_edit(project, grp) if apply_settings else NO_ALPHA_EDIT
                       for grp in groups]
        ref_rgb, ref_group = [], []
        for g, grp in enumerate(groups):
            for h in grp["colors"]:
                ref_rgb.append(palette.hex_to_rgb(h))
                ref_group.append(g)
        ref_rgb = np.array(ref_rgb, dtype=np.uint8)
        ref_group = np.array(ref_group, dtype=np.int64)

        # Exact matches via the packed-integer trick; the rest via nearest Lab.
        ref_packed = _pack_rgb(ref_rgb)
        order = np.argsort(ref_packed)
        pos = np.searchsorted(ref_packed[order], self._packed_colors)
        pos = np.clip(pos, 0, len(order) - 1)
        exact = ref_packed[order][pos] == self._packed_colors
        labels = np.empty(len(self.colors), dtype=np.int64)
        labels[exact] = ref_group[order][pos[exact]]
        missing = np.flatnonzero(~exact)
        if len(missing):
            nearest = _nearest(self.colors_lab[missing], palette.srgb_to_lab(ref_rgb))
            labels[missing] = ref_group[nearest]

        # Drop groups that ended up empty (their colors aren't in this image).
        slots = [grp["slot"] for grp in groups]
        used = np.unique(labels)
        remap = {old: new for new, old in enumerate(used)}
        self.labels = np.array([remap[v] for v in labels], dtype=np.int64) if len(labels) else labels
        self.group_slot = [slots[old] for old in used]
        # (older project files have no "output_hex")
        picked = [grp.get("output_hex") for grp in groups]
        self.output_colors = [palette.hex_to_rgb(h) if (h := picked[old]) else None for old in used]
        # (nor these two)
        self.output_alpha = [max(0, min(255, int(groups[old].get("output_alpha", 255)))) for old in used]
        self.alpha_edits = [alpha_edits[old] for old in used]
        self.order = sorted(range(len(used)), key=lambda g: groups[used[g]].get("position", g))
        self._sync_counts()
        return int(len(missing))
