"""Tests for detail-aware grouping: touch pairs, touch_aware_merge, fidelity.

The idea under test: colors that sit next to each other a lot (wood grain,
plank borders) should stay in separate groups, even when they look similar,
because merging them would erase visible detail.
"""

import json

import numpy as np
import pytest
from PIL import Image

from colormask_mapper import palette
from colormask_mapper.core import (ColorMaskProject, Settings, assign_slots,
                                   touch_aware_merge, weighted_kmeans)
from conftest import make_stripes

# Two near-identical greys (dE ~2) and two moderately different blues (dE ~7.5).
GREY_A, GREY_B = (120, 120, 120), (125, 125, 125)
BLUE_A, BLUE_B = (60, 60, 160), (70, 62, 150)


def rgba(arr_rgb: np.ndarray) -> Image.Image:
    """Opaque RGBA image from an (H, W, 3) uint8 array."""
    alpha = np.full(arr_rgb.shape[:2] + (1,), 255, dtype=np.uint8)
    return Image.fromarray(np.concatenate([arr_rgb, alpha], axis=-1), "RGBA")


def grain_vs_blocks_image() -> Image.Image:
    """[blue A block][grey A/B 1-px stripes][blue B block], 10 rows tall.

    The greys touch each other ~390 times (fine "grain"); the two blues are
    on opposite sides and never touch each other.
    """
    blue_a = np.tile(np.array(BLUE_A, dtype=np.uint8), (10, 10, 1))
    blue_b = np.tile(np.array(BLUE_B, dtype=np.uint8), (10, 10, 1))
    grain = np.zeros((10, 40, 3), dtype=np.uint8)
    grain[:, 0::2] = GREY_A
    grain[:, 1::2] = GREY_B
    return rgba(np.concatenate([blue_a, grain, blue_b], axis=1))


def old_kmeans_grouping(proj: ColorMaskProject) -> None:
    """Group the way version 0.1 did (plain weighted k-means), for comparison."""
    proj.labels = weighted_kmeans(proj.colors_lab, proj.counts, proj.settings.k,
                                  seed=proj.settings.seed)
    g = int(proj.labels.max()) + 1
    proj.group_slot = assign_slots(np.array([proj._rep_lab(i) for i in range(g)]))


# -- touch pairs -------------------------------------------------------------

def test_touch_pairs_counts_neighbors():
    # Two 2-px stripes, 3 rows: exactly one A|B boundary per row = 3 pairs.
    proj = ColorMaskProject(make_stripes([(0, 0, 0), (255, 255, 255)], stripe=2, height=3))
    a, b, count = proj._touch_pairs()
    assert list(a) == [0] and list(b) == [1] and list(count) == [3]


def test_touch_pairs_skip_transparent_pixels():
    # Same image, but the white stripe is transparent: no counted neighbors.
    img = make_stripes([(0, 0, 0), (255, 255, 255)], stripe=2, height=3)
    arr = np.asarray(img).copy()
    arr[:, 2:, 3] = 0
    proj = ColorMaskProject(Image.fromarray(arr, "RGBA"))
    assert len(proj._touch_pairs()[2]) == 0
    # Changing the alpha policy rebuilds them.
    proj.set_alpha_options(ignore_alpha=True)
    assert list(proj._touch_pairs()[2]) == [3]


# -- the merge itself --------------------------------------------------------

def test_touching_colors_stay_apart_kmeans_merges_them():
    proj = ColorMaskProject(grain_vs_blocks_image(), Settings(k=3))
    proj.auto_group()
    g = lambda rgb: proj.labels[proj.color_index_of(rgb)]
    assert g(GREY_A) != g(GREY_B)       # the grain survives...
    assert g(BLUE_A) == g(BLUE_B)       # ...the never-touching blues share a slot

    old = ColorMaskProject(grain_vs_blocks_image(), Settings(k=3))
    old_kmeans_grouping(old)
    g = lambda rgb: old.labels[old.color_index_of(rgb)]
    assert g(GREY_A) == g(GREY_B)       # k-means erases the grain
    assert proj.fidelity_report()["edges_kept"] > old.fidelity_report()["edges_kept"]


def test_high_detail_balance_acts_like_color_clustering():
    # With a huge accuracy weight, similarity wins again: the greys merge.
    proj = ColorMaskProject(grain_vs_blocks_image(), Settings(k=3, detail_balance=1000))
    proj.auto_group()
    assert proj.labels[proj.color_index_of(GREY_A)] == proj.labels[proj.color_index_of(GREY_B)]


def test_touch_aware_merge_small_cases():
    lab = np.array([[0.0, 0, 0], [50.0, 0, 0], [100.0, 0, 0]])
    no_touch = np.zeros((3, 3))
    # k >= number of colors: nothing merges; labels sorted by weight.
    assert list(touch_aware_merge(lab, np.array([1, 5, 3]), no_touch, 3)) == [2, 0, 1]
    # k = 1: everything ends up together.
    assert set(touch_aware_merge(lab, np.ones(3), no_touch, 1)) == {0}
    # Empty input.
    assert len(touch_aware_merge(np.zeros((0, 3)), np.zeros(0), np.zeros((0, 0)), 4)) == 0


def test_wood_like_texture_keeps_more_detail_than_kmeans():
    # 6 planks of different brown tones; each plank has lighter grain lines
    # and a darker border. 6 tones x 3 shades = 18 colors into 8 slots.
    rng = np.random.default_rng(1)
    arr = np.zeros((64, 6 * 12, 3), dtype=np.uint8)
    for p in range(6):
        base = np.array([95 + 9 * p, 65 + 7 * p, 40 + 5 * p])
        plank = np.tile(base, (64, 12, 1))
        grain_cols = rng.choice(np.arange(1, 11), size=4, replace=False)
        plank[:, grain_cols] = base + 6            # grain: slightly lighter
        plank[:, 0] = base - 25                    # border: darker
        arr[:, p * 12:(p + 1) * 12] = plank
    img = rgba(arr)

    new = ColorMaskProject(img, Settings(k=8))
    new.auto_group()
    old = ColorMaskProject(img, Settings(k=8))
    old_kmeans_grouping(old)
    assert new.fidelity_report()["edges_kept"] >= old.fidelity_report()["edges_kept"]


def test_many_colors_use_the_pre_reduce_path():
    # 4096 distinct colors (> PRE_REDUCE_COLORS): still a valid 8-slot mask.
    rng = np.random.default_rng(0)
    img = rgba(rng.integers(0, 256, (64, 64, 3), dtype=np.uint8))
    proj = ColorMaskProject(img, Settings(k=8))
    assert len(proj.colors) > 256
    proj.auto_group()
    assert proj.num_groups == 8
    corners = {tuple(c) for c in palette.SLOT_RGB.values()}
    mask = np.asarray(proj.render_mask().convert("RGB")).reshape(-1, 3)
    assert {tuple(int(v) for v in c) for c in np.unique(mask, axis=0)} <= corners


# -- fidelity report ---------------------------------------------------------

def test_fidelity_perfect_for_exact_corners():
    proj = ColorMaskProject(make_stripes(list(palette.SLOT_RGB.values())))
    proj.auto_group()
    f = proj.fidelity_report()
    assert f["mean_delta_e"] == 0 and f["p95_delta_e"] == 0
    assert f["edges_kept"] == 1.0 and f["contrast_kept"] == 1.0


def test_fidelity_single_group_loses_all_edges():
    proj = ColorMaskProject(make_stripes([(0, 0, 0), (255, 255, 255)]), Settings(k=1))
    proj.auto_group()
    f = proj.fidelity_report()
    assert f["edges_kept"] == 0.0 and f["contrast_kept"] == 0.0
    assert f["mean_delta_e"] > 10


def test_fidelity_needs_groups():
    with pytest.raises(ValueError):
        ColorMaskProject(make_stripes([(1, 2, 3)])).fidelity_report()


# -- settings / projects -----------------------------------------------------

def test_detail_balance_validation():
    with pytest.raises(ValueError):
        Settings(detail_balance=-0.5).validate()


def test_project_without_detail_balance_still_loads(tmp_path):
    # Projects saved by 0.1.x have no detail_balance: it defaults to 1.0,
    # and the saved groups are applied exactly as stored.
    proj = ColorMaskProject(make_stripes([(0, 0, 0), (255, 255, 255), (250, 0, 0)]))
    proj.auto_group()
    data = proj.project_dict()
    del data["settings"]["detail_balance"]
    path = tmp_path / "old.cmproj.json"
    path.write_text(json.dumps(data))

    again = ColorMaskProject(make_stripes([(0, 0, 0), (255, 255, 255), (250, 0, 0)]))
    again.apply_project(path)
    assert again.settings.detail_balance == 1.0
    assert np.array_equal(np.asarray(again.render_mask()), np.asarray(proj.render_mask()))


def test_sampled_clustering_is_as_good_as_the_full_one(monkeypatch):
    """With very many colors k-means only sees a sample; the result must stay close."""
    from colormask_mapper import core
    rng = np.random.default_rng(3)
    points, weights = rng.random((6000, 3)) * 100, rng.integers(1, 50, 6000).astype(float)

    def error(labels):
        assert len(labels) == len(points)
        means = np.array([np.average(points[labels == g], axis=0, weights=weights[labels == g])
                          for g in range(labels.max() + 1)])
        return np.average(np.linalg.norm(points - means[labels], axis=1), weights=weights)
    full = core._cluster(points, weights, 32, 0)
    monkeypatch.setattr(core, "KMEANS_SAMPLE_COLORS", 2000)
    sampled = core._cluster(points, weights, 32, 0)
    assert sampled.max() == full.max() and error(sampled) < error(full) * 1.1
