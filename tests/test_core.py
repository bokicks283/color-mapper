"""Tests for core.py: grouping, slot assignment, edits, alpha, export, projects."""

import json

import numpy as np
import pytest
from PIL import Image

from colormask_mapper import palette
from colormask_mapper.core import ColorMaskProject, Settings, assign_slots, weighted_kmeans
from conftest import TWELVE, make_stripes

CORNERS = {tuple(c) for c in palette.SLOT_RGB.values()}


def mask_colors(img: Image.Image) -> set:
    """Set of distinct RGB colors in an image."""
    arr = np.asarray(img.convert("RGB")).reshape(-1, 3)
    return {tuple(int(v) for v in c) for c in np.unique(arr, axis=0)}


def test_corner_image_maps_to_itself():
    # An image that already uses the 8 exact corners must come out unchanged.
    img = make_stripes(list(palette.SLOT_RGB.values()))
    proj = ColorMaskProject(img)
    proj.auto_group()
    assert proj.num_groups == 8
    assert np.array_equal(np.asarray(proj.render_mask()), np.asarray(img))


def test_twelve_colors_reduce_to_valid_mask(twelve_color_image):
    proj = ColorMaskProject(twelve_color_image, Settings(k=8))
    proj.auto_group()
    assert 1 <= proj.num_groups <= 8
    assert len(set(proj.group_slot)) == proj.num_groups       # slots are distinct
    assert mask_colors(proj.render_mask()) <= CORNERS         # only corner colors


def test_similar_colors_grouped_together(twelve_color_image):
    proj = ColorMaskProject(twelve_color_image, Settings(k=8))
    proj.auto_group()
    g = lambda rgb: proj.labels[proj.color_index_of(rgb)]
    assert g((200, 30, 30)) == g((210, 40, 35))     # the two reds
    assert g((240, 240, 235)) == g((250, 250, 250)) # the two whites


def test_k_limits_groups(twelve_color_image):
    proj = ColorMaskProject(twelve_color_image, Settings(k=3))
    proj.auto_group()
    assert proj.num_groups == 3


def test_kmeans_respects_weights():
    # Two far-apart points, one heavy: with k=1 the result is one group.
    pts = np.array([[0.0, 0, 0], [100.0, 0, 0]])
    assert set(weighted_kmeans(pts, np.array([1, 1000]), 1)) == {0}
    # With k=2 the heavier point gets label 0 (labels sorted by weight).
    labels = weighted_kmeans(pts, np.array([1, 1000]), 2)
    assert labels[1] == 0 and labels[0] == 1


def test_assign_slots_picks_nearest_corners():
    lab = palette.srgb_to_lab(np.array([[250, 10, 10], [5, 5, 5], [10, 10, 240]], dtype=np.uint8))
    assert assign_slots(lab) == ["R", "K", "B"]


def test_representative_color_is_linear_average():
    # Half pure black, half pure white -> linear mean 0.5 -> sRGB 188, not 128.
    img = make_stripes([(0, 0, 0), (255, 255, 255)])
    proj = ColorMaskProject(img, Settings(k=1))
    proj.auto_group()
    assert proj.representative_rgb(0) == (188, 188, 188)


# --- alpha handling ----------------------------------------------------------

def _alpha_image():
    """Left half opaque red, right half a *transparent* green."""
    img = make_stripes([(255, 0, 0), (0, 255, 0)])
    arr = np.asarray(img).copy()
    arr[:, 6:, 3] = 4          # very low alpha on the green half
    return Image.fromarray(arr, "RGBA")


def test_alpha_threshold_excludes_transparent_pixels():
    proj = ColorMaskProject(_alpha_image(), Settings(k=8, alpha_threshold=8))
    proj.auto_group()
    assert proj.num_groups == 1                     # green didn't create a group
    out = np.asarray(proj.render_mask())
    assert (out[:, 6:, 3] == 4).all()               # alpha preserved


def test_alpha_threshold_is_configurable():
    proj = ColorMaskProject(_alpha_image(), Settings(k=8, alpha_threshold=0))
    proj.auto_group()
    assert proj.num_groups == 2                     # threshold 0: green counts


def test_ignore_alpha_makes_everything_opaque():
    proj = ColorMaskProject(_alpha_image(), Settings(k=8, alpha_mode="ignore"))
    proj.auto_group()
    assert proj.num_groups == 2
    assert (np.asarray(proj.render_mask())[..., 3] == 255).all()


def test_invalid_settings_rejected():
    with pytest.raises(ValueError):
        Settings(k=9).validate()
    with pytest.raises(ValueError):
        Settings(alpha_threshold=300).validate()


# --- manual edits ------------------------------------------------------------

def test_set_slot_swaps(twelve_color_image):
    proj = ColorMaskProject(twelve_color_image)
    proj.auto_group()
    a_old, b_old = proj.group_slot[0], proj.group_slot[1]
    proj.set_slot(0, b_old)
    assert proj.group_slot[0] == b_old and proj.group_slot[1] == a_old


def test_merge_and_split(twelve_color_image):
    proj = ColorMaskProject(twelve_color_image, Settings(k=8))
    proj.auto_group()
    n = proj.num_groups
    assert n == 8
    with pytest.raises(ValueError):     # all 8 slots used: can't split
        proj.split_group(0)
    proj.merge_groups(1, 0)
    assert proj.num_groups == n - 1
    new = proj.split_group(0)
    assert proj.num_groups == n
    assert len(set(proj.group_slot)) == n
    assert np.any(proj.labels == new)


def test_move_color_removes_empty_group():
    img = make_stripes([(255, 0, 0), (0, 0, 255)])
    proj = ColorMaskProject(img, Settings(k=2))
    proj.auto_group()
    blue = proj.color_index_of((0, 0, 255))
    red = proj.color_index_of((255, 0, 0))
    assert blue is not None and red is not None   # narrows `int | None` to `int`
    red_group = int(proj.labels[red])              # numpy scalar -> plain int
    proj.move_color(blue, red_group)
    assert proj.num_groups == 1


def test_new_group_from_colors_and_undo():
    img = make_stripes([(255, 0, 0), (250, 5, 5), (0, 0, 255)])
    proj = ColorMaskProject(img, Settings(k=2))
    proj.auto_group()
    snap = proj.snapshot()
    pink = proj.color_index_of((250, 5, 5))
    g = proj.new_group_from_colors([pink])
    assert proj.num_groups == 3 and proj.labels[pink] == g
    assert len(set(proj.group_slot)) == 3
    proj.restore(snap)
    assert proj.num_groups == 2


def test_group_at_pixel(twelve_color_image):
    proj = ColorMaskProject(twelve_color_image)
    proj.auto_group()
    assert proj.group_at_pixel(0, 0) == proj.labels[proj.color_index_of((200, 30, 30))]


# --- export & projects -------------------------------------------------------

def test_export_files_and_report(tmp_path, twelve_color_image):
    proj = ColorMaskProject(twelve_color_image)
    proj.auto_group()
    paths = proj.export(tmp_path, stem="tex", save_reconstruction=True)
    for p in paths.values():
        assert p.exists()
    rep = json.loads(paths["colors_json"].read_text())
    assert len(rep["slots"]) == 8
    used = [s for s in rep["slots"] if s["used"]]
    assert len(used) == proj.num_groups
    # Every original color appears exactly once across the slots.
    all_hex = [m["hex"] for s in used for m in s["original_colors"]]
    assert len(all_hex) == len(set(all_hex)) == 12
    assert sum(s["coverage_percent"] for s in used) == pytest.approx(100, abs=0.01)
    assert "RedColor" in paths["colors_txt"].read_text()


def test_project_roundtrip_reproduces_mask(tmp_path, twelve_color_image):
    proj = ColorMaskProject(twelve_color_image)
    proj.auto_group()
    proj.merge_groups(2, 0)                         # a manual edit
    proj.set_slot(0, "W")
    path = tmp_path / "p.cmproj.json"
    proj.save_project(path)

    again = ColorMaskProject(twelve_color_image)
    missing = again.apply_project(path)
    assert missing == 0
    assert np.array_equal(np.asarray(again.render_mask()), np.asarray(proj.render_mask()))


def test_project_handles_unknown_colors(tmp_path, twelve_color_image):
    proj = ColorMaskProject(twelve_color_image)
    proj.auto_group()
    data = proj.project_dict()
    # A slightly different variant of the texture: one red nudged by 1.
    variant = make_stripes([(201, 30, 30)] + TWELVE[1:])
    other = ColorMaskProject(variant)
    assert other.apply_project(data) == 1
    assert other.labels[other.color_index_of((201, 30, 30))] == \
        proj.labels[proj.color_index_of((200, 30, 30))]
