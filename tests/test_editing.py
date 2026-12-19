"""Tests for the engine behind the editor's tools: moving several colors, finding
similar colors, shades, picked channel colors, alpha editing, export choices."""

import json

import numpy as np
import pytest
from PIL import Image

from colormask_mapper import palette
from colormask_mapper.core import ColorMaskProject, Settings
from conftest import TWELVE, make_stripes


@pytest.fixture
def proj(twelve_color_image):
    p = ColorMaskProject(twelve_color_image, source_path="stripes.png")
    p.auto_group()
    return p


@pytest.fixture
def noisy():
    """Three clouds of colors, hundreds of distinct ones in total."""
    rng = np.random.default_rng(1)
    base = np.array([(180, 60, 50), (60, 150, 70), (70, 80, 190)])
    img = base[rng.integers(0, 3, (64, 64))] + rng.integers(-12, 13, (64, 64, 3))
    p = ColorMaskProject(Image.fromarray(img.astype(np.uint8), "RGB"), Settings(k=3))
    p.auto_group()
    return p


def consistent(p):
    """The project's lists agree, and no channel is empty."""
    used = sorted(set(p.labels.tolist()))
    assert used == list(range(p.num_groups))
    assert len(p.output_colors) == p.num_groups == len(set(p.group_slot))


# ------------------------------------------------- moving several colors ----

def test_move_colors_returns_the_shifted_target(proj):
    whole_first = proj.group_members(0)
    last = proj.num_groups - 1
    slot = proj.group_slot[last]
    after = proj.move_colors(whole_first, last)         # empties channel 0
    assert after == last - 1 and proj.group_slot[after] == slot
    assert set(proj.labels[whole_first].tolist()) == {after}
    consistent(proj)


def test_merge_many_keeps_the_first(proj):
    slot, n = proj.group_slot[3], proj.num_groups
    everything = np.isin(proj.labels, [0, 3, 5])
    g = proj.merge_many([3, 0, 5])
    assert proj.group_slot[g] == slot and proj.num_groups == n - 2
    assert np.array_equal(proj.labels == g, everything)
    consistent(proj)


def test_new_channel_from_several_colors(proj):
    proj.merge_many([0, 1, 2])
    picked = proj.group_members(0)[:2]
    g = proj.new_group_from_colors(picked)
    assert np.array_equal(np.sort(proj.group_members(g)), np.sort(picked))
    consistent(proj)


def test_new_channel_when_full_only_works_if_one_is_emptied(proj):
    assert proj.num_groups == 8
    big = max(range(8), key=lambda g: len(proj.group_members(g)))
    with pytest.raises(ValueError, match="8 channels"):
        proj.new_group_from_colors(proj.group_members(big)[:1])
    consistent(proj)                                     # nothing half-done
    two_whole = np.concatenate([proj.group_members(0), proj.group_members(1)])
    proj.new_group_from_colors(two_whole)
    assert proj.num_groups == 7
    consistent(proj)


# --------------------------------------------------------- finding colors ----

def test_similar_colors(proj):
    red = proj.color_index_of((200, 30, 30))
    assert list(proj.similar_colors(red, 0)) == [red]
    near = {tuple(int(v) for v in proj.colors[i]) for i in proj.similar_colors(red, 12)}
    assert near == {(200, 30, 30), (210, 40, 35)}
    assert len(proj.similar_colors(red, 500)) == len(proj.colors)


def test_colors_in_box(proj):
    # Stripes are 6 px wide: x 3..8 covers the first two, whichever corner comes first.
    expected = {proj.color_index_of(TWELVE[0]), proj.color_index_of(TWELVE[1])}
    assert set(proj.colors_in_box(3, 0, 8, 4).tolist()) == expected
    assert set(proj.colors_in_box(8, 4, 3, 0).tolist()) == expected
    assert set(proj.colors_in_box(-50, -50, 2, 2).tolist()) == {proj.color_index_of(TWELVE[0])}


def test_box_skips_transparent_pixels():
    alpha = np.full((10, 72), 255, np.uint8)
    alpha[:, :6] = 0
    p = ColorMaskProject(make_stripes(TWELVE, alpha=alpha))
    first, second = p.color_index_of(TWELVE[0]), p.color_index_of(TWELVE[1])
    assert p.colors_in_box(0, 0, 11, 9).tolist() == [second]
    assert p.colors_in_box(0, 0, 3, 3).tolist() == [first]      # nothing else there


def test_shades_cover_every_color_once(noisy):
    for g in range(noisy.num_groups):
        members = noisy.group_members(g)
        assert len(members) > 100
        shades = noisy.shades(g, 24)
        assert 2 <= len(shades) <= 24
        assert sorted(np.concatenate(shades).tolist()) == sorted(members.tolist())
        sizes = [int(noisy.counts[s].sum()) for s in shades]
        assert sizes == sorted(sizes, reverse=True)
        for s in shades:
            assert noisy.counts[s[0]] == noisy.counts[s].max()


def test_few_colors_are_their_own_shades(proj):
    assert [len(s) for s in proj.shades(0)] == [1] * len(proj.group_members(0))


# --------------------------------------------------- picked output colors ----

def test_picked_color_reaches_every_output(proj, tmp_path):
    original = proj.representative_rgb(0)
    proj.set_output_color(0, (1, 2, 3))
    assert proj.output_rgb(0) == (1, 2, 3) and proj.representative_rgb(0) == original
    x = int(np.flatnonzero(proj.labels[proj.inverse] == 0)[0]) % proj.width
    assert proj.render_reconstruction().getpixel((x, 0))[:3] == (1, 2, 3)
    entry = next(s for s in proj.colors_report()["slots"] if s["slot"] == proj.group_slot[0])
    assert (entry["hex"], entry["edited"]) == ("010203", True)
    assert entry["original_hex"] == palette.rgb_to_hex(original)
    text = proj.colors_text()
    assert "#010203" in text and f"original #{palette.rgb_to_hex(original)}" in text
    proj.set_output_color(0, None)
    assert proj.output_rgb(0) == original


def test_picked_colors_follow_their_channel(proj):
    proj.set_output_color(4, (9, 9, 9))
    slot = proj.group_slot[4]
    g = proj.merge_many([4, 0])
    assert proj.output_rgb(g) == (9, 9, 9) and proj.group_slot[g] == slot
    new = proj.split_group(g) if len(proj.group_members(g)) > 1 else None
    if new is not None:
        assert not proj.is_color_edited(new) and proj.is_color_edited(g)
    consistent(proj)


def test_undo_restores_colors_and_alpha_but_not_the_file_type(proj):
    before = proj.snapshot()
    proj.set_output_color(0, (1, 2, 3))
    proj.set_alpha_options(strength=50, invert=True)
    proj.auto_group(k=3)
    assert proj.output_colors == [None] * 3                # Auto Assign drops picked colors
    proj.settings.image_format = "tga"
    proj.restore(before)
    assert proj.num_groups == 8 and not proj.is_color_edited(0)
    assert not proj.settings.alpha_edited and proj.settings.k == 8
    assert proj.settings.image_format == "tga"
    assert proj.total_counted == proj.width * proj.height


def test_project_file_keeps_picked_colors_and_old_files_load(proj, tmp_path, twelve_color_image):
    proj.set_output_color(2, (10, 200, 30))
    proj.set_alpha_options(strength=80)
    path = tmp_path / "a.cmproj.json"
    proj.save_project(path)
    again = ColorMaskProject(twelve_color_image)
    again.apply_project(path)
    assert again.output_rgb(2) == (10, 200, 30) and not again.is_color_edited(0)
    assert again.settings.alpha_strength == 80

    old = json.loads(path.read_text(encoding="utf-8"))      # as written by v0.2.0
    for grp in old["groups"]:
        del grp["output_hex"], grp["original_hex"]
    for key in ("alpha_strength", "alpha_contrast", "alpha_invert"):
        del old["settings"][key]
    again.apply_project(old)
    assert again.output_colors == [None] * again.num_groups
    assert not again.settings.alpha_edited


def test_color_shift():
    S = palette.ColorShift
    assert S().apply((12, 130, 200)) == (12, 130, 200)
    assert S(tint=(255, 0, 0), strength=100).apply((0, 0, 255)) == (255, 0, 0)
    assert S(tint=(255, 0, 0), strength=50).apply((0, 0, 0)) == (128, 0, 0)
    assert S(hue=120).apply((255, 0, 0)) == (0, 255, 0)
    assert S(saturation=-100).apply((200, 40, 40)) == (200, 200, 200)
    assert S(brightness=-50).apply((200, 100, 50)) == (100, 50, 25)


# ----------------------------------------------------------- alpha editing ---

def alpha_project():
    alpha = np.tile(np.repeat(np.array([0, 64, 128, 255], np.uint8), 18), (10, 1))
    return ColorMaskProject(make_stripes(TWELVE, alpha=alpha))


@pytest.mark.parametrize("options, expected", [
    ({}, [0, 64, 128, 255]),
    ({"strength": 50}, [0, 32, 64, 128]),
    ({"strength": 200}, [0, 128, 255, 255]),
    ({"invert": True}, [255, 191, 127, 0]),
    ({"contrast": 100}, [0, 0, 255, 255]),
    ({"contrast": -100}, [128, 128, 128, 128]),
])
def test_alpha_edits(options, expected):
    p = alpha_project()
    p.set_alpha_options(**options)
    assert p.alpha_channel()[0, ::18].tolist() == expected
    assert p.rgba[0, ::18, 3].tolist() == [0, 64, 128, 255]      # the original is untouched
    p.auto_group()
    assert np.asarray(p.render_mask())[0, ::18, 3].tolist() == expected


def test_cutoff_uses_the_edited_alpha():
    p = alpha_project()
    p.set_alpha_options(alpha_threshold=100)
    assert p.total_counted == 10 * 36
    p.set_alpha_options(strength=200)
    assert p.total_counted == 10 * 54
    p.set_alpha_options(ignore_alpha=True)
    assert p.total_counted == 10 * 72 and (p.alpha_channel() == 255).all()


def test_bad_alpha_values_change_nothing(proj):
    with pytest.raises(ValueError):
        proj.set_alpha_options(strength=999)
    assert proj.settings.alpha_strength == 100


# ----------------------------------------------------------- export choices --

@pytest.mark.parametrize("flags, names", [
    ({"save_mask": True}, {"stripes_mask.png"}),
    ({"save_reconstruction": True}, {"stripes_reconstruction.png"}),
    ({"save_text": True, "save_json": True}, {"stripes_colors.txt", "stripes_colors.json"}),
])
def test_only_the_chosen_files_are_written(proj, tmp_path, flags, names):
    off = dict.fromkeys(["save_mask", "save_text", "save_json", "save_project",
                         "save_reconstruction"], False)
    paths = proj.export(tmp_path, **{**off, **flags})
    assert {f.name for f in tmp_path.iterdir()} == names == {p.name for p in paths.values()}
