"""core.py - the engine: image analysis, color grouping, slot mapping, export.

How this fits in
----------------
``cli.py`` and ``gui.py`` are thin front-ends. Both create a
:class:`ColorMaskProject`, call its methods, and save the results. Nothing in
this file knows about terminals or windows, which makes it easy to test.

The pipeline
------------
1. **Load** the image as RGBA and decide which pixels "count" (alpha policy).
2. **Unique colors**: a 2048x2048 texture has 4 million pixels but usually
   only a few thousand distinct colors. We find the distinct colors once,
   remember which pixel uses which color (the *inverse index*), and from then
   on do all the expensive math on the small list of colors instead of on
   millions of pixels.
3. **Group** the colors into at most 8 groups with weighted k-means in Lab.
4. **Assign** each group to one of the 8 RGBCMYWK slots.
5. Let the user **edit** groups (merge, split, move colors, change slots).
6. **Render** the mask: look up each pixel's color -> group -> slot corner.
7. **Export** the mask PNG, plus each slot's original color as hex.

Key data (all numpy arrays)
---------------------------
``colors``   (N, 3) uint8   every distinct RGB color in the image
``inverse``  (H*W,) int     for each pixel, the index of its color in ``colors``
``counts``   (N,)   int     how many *counted* pixels use each color
``labels``   (N,)   int     which group each color belongs to (0..G-1)
``group_slot``      list    slot key ("R", "G", ...) of each group
"""

from __future__ import annotations

import itertools
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from . import __version__, palette

MAX_GROUPS = len(palette.SLOT_KEYS)  # 8: one group per slot, never more.
PROJECT_SUFFIX = ".cmproj.json"


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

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
        ignore_alpha: If True, alpha is ignored completely: every pixel counts
            and the output mask is fully opaque (alpha 255 everywhere).
        seed: Random seed for k-means, so the same image always gives the
            same suggestion.
    """
    k: int = 8
    alpha_threshold: int = 8
    ignore_alpha: bool = False
    seed: int = 0

    def validate(self) -> None:
        if not 1 <= self.k <= MAX_GROUPS:
            raise ValueError(f"k must be between 1 and {MAX_GROUPS}, got {self.k}")
        if not 0 <= self.alpha_threshold <= 255:
            raise ValueError(f"alpha_threshold must be 0-255, got {self.alpha_threshold}")


# ---------------------------------------------------------------------------
# Small numpy helpers
# ---------------------------------------------------------------------------

def _pack_rgb(rgb: np.ndarray) -> np.ndarray:
    """Pack (..., 3) uint8 colors into single uint32 integers 0xRRGGBB.

    Why: ``np.unique`` on rows of a 2-D array is slow, but on a flat array of
    integers it's a fast sort. Packing turns each color into one sortable
    number: red goes into bits 16-23, green into 8-15, blue into 0-7.
    """
    rgb = rgb.astype(np.uint32)
    return (rgb[..., 0] << 16) | (rgb[..., 1] << 8) | rgb[..., 2]


def _unpack_rgb(packed: np.ndarray) -> np.ndarray:
    """Inverse of :func:`_pack_rgb`: uint32 0xRRGGBB -> (..., 3) uint8."""
    return np.stack([(packed >> 16) & 255, (packed >> 8) & 255, packed & 255],
                    axis=-1).astype(np.uint8)


def _sq_dists(points: np.ndarray, centers: np.ndarray) -> np.ndarray:
    """Squared Euclidean distance from every point to every center.

    Broadcasting: ``points[:, None, :]`` has shape (N, 1, 3) and
    ``centers[None, :, :]`` has shape (1, K, 3). Subtracting them makes numpy
    "stretch" both to (N, K, 3), i.e. every point minus every center, with no
    Python loop. Summing the last axis gives an (N, K) distance table.
    """
    diff = points[:, None, :] - centers[None, :, :]
    return np.einsum("nkd,nkd->nk", diff, diff)  # sum of squares over d, fast


def _nearest(points: np.ndarray, centers: np.ndarray, chunk: int = 200_000) -> np.ndarray:
    """Index of the nearest center for each point.

    Processed in chunks so that (N x K x 3) temporary arrays never get huge
    when N is millions (e.g. noisy photos) and K is large.
    """
    out = np.empty(len(points), dtype=np.int64)
    step = max(1, chunk // max(1, len(centers)))
    for start in range(0, len(points), step):
        out[start:start + step] = _sq_dists(points[start:start + step], centers).argmin(axis=1)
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


def _relabel_by_weight(labels: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Renumber labels 0..G-1 by descending total weight, dropping empty ones."""
    uniq = np.unique(labels)
    totals = np.array([weights[labels == u].sum() for u in uniq])
    order = uniq[np.argsort(-totals, kind="stable")]
    remap = np.empty(labels.max() + 1, dtype=np.int64)
    remap[order] = np.arange(len(order))
    return remap[labels]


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


class ColorMaskProject:
    """An image, its unique-color analysis, and the editable color->slot mapping.

    Typical use::

        proj = ColorMaskProject.from_file("crate.png", Settings(k=6))
        proj.auto_group()                 # suggest groups + slots
        proj.merge_groups(4, 2)           # optional manual edits
        proj.export("out/")               # write mask + colors
    """

    # -- construction -------------------------------------------------------

    def __init__(self, image: Image.Image, settings: Settings | None = None,
                 source_path: str | Path | None = None):
        self.settings = settings or Settings()
        self.settings.validate()
        self.source_path = Path(source_path) if source_path else None

        # Convert to RGBA so every image (RGB, palette, grayscale, 16-bit...)
        # looks the same to the rest of the code: (H, W, 4) uint8.
        self.rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
        self.height, self.width = self.rgba.shape[:2]

        # Distinct colors + inverse index (see module docstring).
        packed = _pack_rgb(self.rgba[..., :3]).ravel()
        uniq, self.inverse = np.unique(packed, return_inverse=True)
        self.inverse = self.inverse.ravel()  # numpy 2 may keep the input shape
        self.colors = _unpack_rgb(uniq)
        self.colors_lab = palette.srgb_to_lab(self.colors)
        self._packed_colors = uniq          # sorted: lets us look colors up fast

        self.labels = np.zeros(len(self.colors), dtype=np.int64)
        self.group_slot: list[str] = []
        self._update_counts()

    @classmethod
    def from_file(cls, path: str | Path, settings: Settings | None = None) -> "ColorMaskProject":
        """Open an image file (PNG, TGA, JPG, BMP...) and build a project.

        ``@classmethod`` means it's called on the class itself
        (``ColorMaskProject.from_file(...)``) and receives the class as
        ``cls``, a common pattern for "alternative constructors".
        """
        with Image.open(path) as img:
            img.load()  # read pixels now, before the file is closed
            return cls(img, settings, source_path=path)

    # -- alpha policy -------------------------------------------------------

    def _update_counts(self) -> None:
        """Recompute which pixels count, and how many counted pixels per color.

        Called at load and whenever alpha settings change.
        """
        alpha = self.rgba[..., 3].ravel()
        if self.settings.ignore_alpha:
            counted = np.ones(alpha.shape, dtype=bool)
        else:
            counted = alpha >= self.settings.alpha_threshold
        self.counted_mask = counted
        # bincount over the inverse index of counted pixels = pixels per color.
        self.counts = np.bincount(self.inverse[counted], minlength=len(self.colors))
        self.total_counted = int(counted.sum())

    def set_alpha_options(self, alpha_threshold: int | None = None,
                          ignore_alpha: bool | None = None) -> None:
        """Change the alpha policy. Groups are kept; coverage numbers update."""
        if alpha_threshold is not None:
            self.settings.alpha_threshold = int(alpha_threshold)
        if ignore_alpha is not None:
            self.settings.ignore_alpha = bool(ignore_alpha)
        self.settings.validate()
        self._update_counts()

    # -- grouping -----------------------------------------------------------

    @property
    def num_groups(self) -> int:
        return len(self.group_slot)

    def auto_group(self, k: int | None = None) -> None:
        """Suggest groups with k-means and assign slots automatically.

        Only colors used by counted pixels steer the clustering. Colors that
        appear only in transparent pixels are then attached to their nearest
        group, so they still get a sensible slot (useful for mip-map edges).
        """
        if k is not None:
            self.settings.k = int(k)
        self.settings.validate()

        active = self.counts > 0
        if not active.any():                 # fully transparent image
            active = np.ones(len(self.colors), dtype=bool)
        idx = np.flatnonzero(active)
        sub = weighted_kmeans(self.colors_lab[idx], self.counts[idx],
                              self.settings.k, seed=self.settings.seed)
        g = int(sub.max()) + 1
        centers = np.array([self._weighted_lab_mean(idx[sub == i]) for i in range(g)])
        self.labels = _nearest(self.colors_lab, centers)
        self.labels[idx] = sub              # keep exact k-means result for active colors
        self.group_slot = assign_slots(np.array([self._rep_lab(i) for i in range(g)]))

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
        lin = palette.srgb_to_linear(self.colors[members])
        mean = (lin * w[:, None]).sum(axis=0) / w.sum()
        r, g_, b = (int(v) for v in palette.linear_to_srgb(mean))  # g_: `g` is the group arg
        return (r, g_, b)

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
        self.labels[self.labels == src] = dst
        self._remove_group(src)

    def move_color(self, color_index: int, dst: int) -> None:
        """Move a single color into group ``dst``. Empties are removed."""
        src = int(self.labels[color_index])
        self.labels[color_index] = dst
        if not np.any(self.labels == src):
            self._remove_group(src)

    def split_group(self, g: int) -> int:
        """Split group ``g`` in two with k-means (k=2). Returns the new group's index.

        The new group takes the free slot closest to its color.

        Raises:
            ValueError: if all 8 slots are already used, or the group has
                only one color.
        """
        if self.num_groups >= MAX_GROUPS:
            raise ValueError("All 8 slots are in use: merge two groups first.")
        members = np.flatnonzero(self.labels == g)
        if len(members) < 2:
            raise ValueError("This group has only one color; it can't be split.")
        sub = weighted_kmeans(self.colors_lab[members], self.counts[members], 2,
                              seed=self.settings.seed)
        if sub.max() == 0:
            raise ValueError("This group's colors are too uniform to split.")
        new = self.num_groups
        self.labels[members[sub == 1]] = new   # label 1 = the smaller half
        free = [s for s in palette.SLOT_KEYS if s not in self.group_slot]
        corner_lab = palette.srgb_to_lab(np.array([palette.SLOT_RGB[s] for s in free], dtype=np.uint8))
        best = int(np.argmin(_sq_dists(self._rep_lab(new)[None, :], corner_lab)[0]))
        self.group_slot.append(free[best])
        return new

    def new_group_from_colors(self, color_indices) -> int:
        """Pull the given colors out into a brand-new group; return its index.

        The new group takes the free slot closest to its color. Groups left
        empty by the move are removed (which can shift indices, so the
        returned index is looked up *after* cleanup).

        Raises:
            ValueError: if all 8 slots are already in use.
        """
        if self.num_groups >= MAX_GROUPS:
            raise ValueError("All 8 slots are in use: merge two groups first.")
        idx = np.atleast_1d(np.asarray(color_indices, dtype=np.int64))
        old_groups = set(int(v) for v in self.labels[idx])
        new = self.num_groups
        self.labels[idx] = new
        free = [s for s in palette.SLOT_KEYS if s not in self.group_slot]
        corner_lab = palette.srgb_to_lab(np.array([palette.SLOT_RGB[s] for s in free], dtype=np.uint8))
        best = int(np.argmin(_sq_dists(self._rep_lab(new)[None, :], corner_lab)[0]))
        self.group_slot.append(free[best])
        # Remove emptied groups, highest index first so lower indices stay valid.
        for g in sorted(old_groups, reverse=True):
            if not np.any(self.labels == g):
                self._remove_group(g)
        return int(self.labels[idx[0]])

    def snapshot(self) -> tuple[np.ndarray, list[str]]:
        """A copy of the editable state, for the GUI's undo stack."""
        return self.labels.copy(), list(self.group_slot)

    def restore(self, snap: tuple[np.ndarray, list[str]]) -> None:
        self.labels, self.group_slot = snap[0].copy(), list(snap[1])

    def _remove_group(self, g: int) -> None:
        """Delete an (already empty) group and shift higher group numbers down."""
        self.group_slot.pop(g)
        self.labels[self.labels > g] -= 1

    def group_at_pixel(self, x: int, y: int) -> int:
        """Which group the pixel at (x, y) belongs to (used by click-to-select)."""
        return int(self.labels[self.inverse[y * self.width + x]])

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

    def _render(self, lut_rgb: np.ndarray) -> Image.Image:
        """Build an image by looking up each pixel's group in ``lut_rgb``.

        ``lut_rgb[self.labels]`` gives a color per *unique color*; indexing
        that with ``self.inverse`` expands it to every *pixel*. Two lookups
        and a reshape replace a loop over millions of pixels.
        """
        per_color = lut_rgb[self.labels]
        rgb = per_color[self.inverse].reshape(self.height, self.width, 3)
        if self.settings.ignore_alpha:
            alpha = np.full((self.height, self.width, 1), 255, dtype=np.uint8)
        else:
            alpha = self.rgba[..., 3:4]
        return Image.fromarray(np.concatenate([rgb, alpha], axis=-1), "RGBA")

    def render_mask(self) -> Image.Image:
        """The 8-color mask: every pixel is exactly one RGBCMYWK corner color."""
        lut = np.array([palette.SLOT_RGB[s] for s in self.group_slot], dtype=np.uint8)
        return self._render(lut)

    def render_reconstruction(self) -> Image.Image:
        """Preview of the result in Unreal: the mask recolored with each group's
        representative color, i.e. what you get after pasting the hex values."""
        lut = np.array([self.representative_rgb(g) for g in range(self.num_groups)], dtype=np.uint8)
        return self._render(lut)

    # -- export -------------------------------------------------------------

    def colors_report(self) -> dict:
        """Everything you need to set up the material instance, as a dict.

        One entry per slot (all 8, unused ones flagged), with the parameter
        name, the hex to paste, linear floats, coverage and every original
        color that was merged into it.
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
                lin = palette.srgb_to_linear(np.array(info.rep_rgb))
                entry.update({
                    "hex": palette.rgb_to_hex(info.rep_rgb),
                    "srgb": list(info.rep_rgb),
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
            "tool": "colormask-mapper",
            "version": __version__,
            "source": self.source_path.name if self.source_path else None,
            "size": [self.width, self.height],
            "settings": asdict(self.settings),
            "slots": slots,
        }

    def colors_text(self, max_members: int = 16) -> str:
        """A human-friendly version of :meth:`colors_report` for a .txt file."""
        rep = self.colors_report()
        lines = [
            f"ColorMask Mapper {rep['version']}  -  source: {rep['source']}  ({rep['size'][0]}x{rep['size'][1]})",
            "Paste each hex into the matching material-instance parameter (color picker > Hex sRGB).",
            "",
        ]
        for s in rep["slots"]:
            if not s["used"]:
                lines.append(f"{s['parameter']:<13} (unused)")
                continue
            lines.append(f"{s['parameter']:<13} #{s['hex']}   coverage {s['coverage_percent']:6.2f}%   "
                         f"linear ({s['linear'][0]:.4f}, {s['linear'][1]:.4f}, {s['linear'][2]:.4f})")
            members = s["original_colors"]
            shown = ", ".join("#" + m["hex"] for m in members[:max_members])
            more = f"  (+{len(members) - max_members} more in the JSON)" if len(members) > max_members else ""
            lines.append(f"{'':13} original colors: {shown}{more}")
        return "\n".join(lines) + "\n"

    def export(self, out_dir: str | Path, stem: str | None = None,
               save_project: bool = True, save_reconstruction: bool = False) -> dict[str, Path]:
        """Write all output files and return their paths.

        Files: ``<stem>_mask.png``, ``<stem>_colors.json``, ``<stem>_colors.txt``,
        optionally ``<stem>_reconstruction.png`` and ``<stem>.cmproj.json``.
        """
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        stem = stem or (self.source_path.stem if self.source_path else "image")
        paths = {
            "mask": out / f"{stem}_mask.png",
            "colors_json": out / f"{stem}_colors.json",
            "colors_txt": out / f"{stem}_colors.txt",
        }
        self.render_mask().save(paths["mask"])
        paths["colors_json"].write_text(json.dumps(self.colors_report(), indent=2), encoding="utf-8")
        paths["colors_txt"].write_text(self.colors_text(), encoding="utf-8")
        if save_reconstruction:
            paths["reconstruction"] = out / f"{stem}_reconstruction.png"
            self.render_reconstruction().save(paths["reconstruction"])
        if save_project:
            paths["project"] = out / f"{stem}{PROJECT_SUFFIX}"
            self.save_project(paths["project"])
        return paths

    # -- project files (save / re-apply manual edits) -----------------------

    def project_dict(self) -> dict:
        """The editable mapping as plain JSON-friendly data."""
        return {
            "tool": "colormask-mapper",
            "version": __version__,
            "source": str(self.source_path) if self.source_path else None,
            "settings": asdict(self.settings),
            "groups": [
                {"slot": slot, "colors": [palette.rgb_to_hex(self.colors[i])
                                          for i in self.group_members(g)]}
                for g, slot in enumerate(self.group_slot)
            ],
        }

    def save_project(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.project_dict(), indent=1), encoding="utf-8")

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
        project: dict = data if isinstance(data, dict) else \
            json.loads(Path(data).read_text(encoding="utf-8"))
        if apply_settings and "settings" in project:
            known = {f for f in Settings.__dataclass_fields__}
            self.settings = Settings(**{k: v for k, v in project["settings"].items() if k in known})
            self.settings.validate()
            self._update_counts()

        groups = project["groups"]
        if not groups or len(groups) > MAX_GROUPS:
            raise ValueError("Project must contain 1-8 groups.")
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
        return int(len(missing))
