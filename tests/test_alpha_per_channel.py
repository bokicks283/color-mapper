"""Tests for alpha edits that belong to a channel: the engine, then the panel."""

import numpy as np
import pytest
from PIL import Image

from colormask_mapper import palette
from colormask_mapper.core import NO_ALPHA_EDIT, AlphaEdit, ColorMaskProject
from colormask_mapper.ui.render import render_input, render_views
from conftest import TWELVE, make_stripes
from test_ui_round3 import NONE, SHIFT, open_image, wait_idle  # noqa: F401


def fading() -> Image.Image:
    """12 stripes of 60 pixels; the alpha goes from 25 to 250 down the rows."""
    return make_stripes(TWELVE, alpha=np.tile(np.arange(25, 251, 25, dtype=np.uint8)[:, None], (1, 72)))


@pytest.fixture
def proj():
    p = ColorMaskProject(fading())
    p.auto_group()
    return p


def alpha(image: Image.Image) -> np.ndarray:
    return np.asarray(image)[..., 3].astype(int)


def group_map(p: ColorMaskProject) -> np.ndarray:
    return p.labels[p.inverse].reshape(p.height, p.width)


def check_counts(p: ColorMaskProject) -> None:
    """The counts are what a fresh look at every pixel gives."""
    table = np.stack([e.table() for e in p.alpha_edits])
    counted = table[group_map(p), p.rgba[..., 3]] >= p.settings.alpha_threshold
    assert p.total_counted == counted.sum()
    assert np.array_equal(p.counted_mask, counted.ravel())
    assert np.array_equal(p.counts, np.bincount(p.inverse[counted.ravel()], minlength=len(p.colors)))


# ------------------------------------------------------------- engine ------

def test_editing_one_channel_changes_only_its_pixels(proj):
    before, mine = alpha(proj.render_mask()), group_map(proj) == 2
    swatches = proj.color_alpha()[0].copy()
    proj.set_alpha_edit([2], strength=50)
    want = np.where(mine, np.round(before * 0.5), before)
    views = render_views(render_input(proj, ("Original", "Color Map", "Reconstruction", "Alpha")))
    for got in (alpha(proj.render_mask()), alpha(proj.render_reconstruction()), proj.alpha_channel()):
        assert np.abs(got.astype(int) - want).max() <= 1
    for y, x in ((5, 1), (5, 20), (9, 40), (2, 70)):
        for name in ("Original", "Color Map", "Reconstruction"):
            assert abs(views[name].pixelColor(x, y).alpha() - want[y, x]) <= 1
        assert abs(views["Alpha"].pixelColor(x, y).red() - want[y, x]) <= 1
    now, members = proj.color_alpha()[0], proj.labels == 2
    assert np.allclose(now[~members], swatches[~members]) and (now[members] < swatches[members]).all()
    assert proj.rgba[5, 5, 3] == 150                      # the image itself stays as it was


def test_all_channels_is_the_same_as_each_channel(proj):
    other = ColorMaskProject(fading())
    other.auto_group()
    proj.set_alpha_edit(strength=70, contrast=30, invert=True)
    other.set_alpha_edit([0], strength=70, contrast=30, invert=True)
    assert other.alpha_edits_differ and not proj.alpha_edits_differ
    other.set_alpha_edit(list(range(1, other.num_groups)), strength=70, contrast=30, invert=True)
    assert np.array_equal(np.asarray(proj.render_mask()), np.asarray(other.render_mask()))
    assert proj.total_counted == other.total_counted


def test_only_given_values_change_and_bad_ones_change_nothing(proj):
    proj.set_alpha_edit([1], contrast=40)
    proj.set_alpha_edit([0, 1], strength=50)
    assert proj.alpha_edits[:3] == [AlphaEdit(50), AlphaEdit(50, 40), NO_ALPHA_EDIT]
    with pytest.raises(ValueError):
        proj.set_alpha_edit([0, 1], contrast=200)
    assert proj.alpha_edits[:2] == [AlphaEdit(50), AlphaEdit(50, 40)]


def test_cutoff_looks_at_each_channels_edits(proj):
    proj.set_alpha_options(alpha_threshold=100)
    n = proj.total_counted
    coverage = proj.group_info(2).pixel_count
    proj.set_alpha_edit([2], strength=200)
    assert proj.group_info(2).pixel_count > coverage and proj.total_counted > n
    check_counts(proj)


def test_moving_and_merging_take_the_targets_edits(proj):
    proj.set_alpha_options(alpha_threshold=100)
    proj.set_alpha_edit([0], strength=0)
    check_counts(proj)
    color = int(proj.group_members(3)[0])
    dst = proj.move_colors([color], 0)
    assert proj.counts[color] == 0                        # it's invisible now
    check_counts(proj)
    other = next(g for g in range(proj.num_groups) if g != dst)
    g = proj.merge_many([other, dst])
    assert proj.alpha_edits[g] == NO_ALPHA_EDIT and proj.counts[color] > 0
    check_counts(proj)


def test_split_keeps_the_picture(proj):
    proj.merge_many([0, 1, 2])
    proj.set_alpha_edit([0], strength=40, invert=True)
    before = proj.alpha_channel().copy()
    new = proj.split_group(0)
    assert proj.alpha_edits[new] == proj.alpha_edits[0] == AlphaEdit(40, 0, True)
    assert np.array_equal(proj.alpha_channel(), before)
    check_counts(proj)


def test_new_channel_from_colors(proj):
    proj.merge_many([0, 1, 2])                            # room for new channels
    proj.set_alpha_edit([0], strength=40)
    a, b = proj.group_members(0)[:2]
    assert proj.alpha_edits[proj.new_group_from_colors([a])] == AlphaEdit(40)
    plain = next(int(proj.group_members(g)[0]) for g in range(proj.num_groups)
                 if proj.alpha_edits[g] == NO_ALPHA_EDIT)
    assert proj.alpha_edits[proj.new_group_from_colors([b, plain])] == NO_ALPHA_EDIT
    check_counts(proj)


def test_auto_assign_keeps_only_shared_edits(proj):
    proj.set_alpha_edit(strength=60)
    proj.auto_group(k=5)
    assert proj.alpha_edits == [AlphaEdit(60)] * 5
    proj.set_alpha_edit([1], strength=10)
    proj.set_alpha_options(alpha_threshold=100)
    before = proj.snapshot()
    proj.auto_group(k=4)
    assert proj.alpha_edits == [NO_ALPHA_EDIT] * 4
    check_counts(proj)
    assert proj.would_recount(before)
    proj.restore(before)
    assert proj.alpha_edits[1] == AlphaEdit(10)
    check_counts(proj)


def test_pixels_are_only_counted_again_when_needed(proj, monkeypatch):
    rounds = []
    original = ColorMaskProject._update_counts
    monkeypatch.setattr(ColorMaskProject, "_update_counts",
                        lambda self: (rounds.append(1), original(self))[1])
    proj.set_alpha_edit(strength=50)
    assert len(rounds) == 1
    proj.move_colors([0], 3)                              # every channel has the same edits
    proj.merge_many([1, 2])
    proj.auto_group(k=8)
    proj.detached()
    assert len(rounds) == 1
    proj.set_alpha_edit([0], strength=90)
    proj.detached()                                       # (a copy for a background job)
    assert len(rounds) == 2


def test_project_files(proj, tmp_path):
    proj.set_alpha_edit([2], strength=30, contrast=-20, invert=True)
    proj.save_project(tmp_path / "a.cmproj.json")
    again = ColorMaskProject(fading())
    again.apply_project(tmp_path / "a.cmproj.json")
    assert again.alpha_edits == proj.alpha_edits
    assert np.array_equal(np.asarray(again.render_mask()), np.asarray(proj.render_mask()))
    check_counts(again)
    slot = next(s for s in proj.colors_report()["slots"] if s["slot"] == proj.group_slot[2])
    assert slot["alpha_edits"] == {"strength": 30, "contrast": -20, "invert": True}

    old = proj.project_dict()                             # one set for the whole image
    for group in old["groups"]:
        del group["alpha_edits"]
    old["settings"].update(alpha_strength=80, alpha_contrast=5, alpha_invert=True)
    again.apply_project(old)
    assert again.alpha_edits == [AlphaEdit(80, 5, True)] * again.num_groups
    check_counts(again)


# -------------------------------------------------------------- panel ------

@pytest.fixture
def win(open_image):  # noqa: F811
    return open_image(fading())


def test_panel_follows_the_selection_both_ways(win, qtbot):
    win._on_channel_clicked(2, NONE)
    win._on_channel_clicked(4, SHIFT)
    win.show_alpha_panel()
    panel, p = win.alpha_panel, win.project
    wait_idle(qtbot, win)
    overlays = {n: pane.view.overlay.pixmap() for n, pane in win.viewport.panes.items()}
    assert not overlays["Alpha"].isNull() and overlays["Original"].isNull()  # real transparency there
    assert win._targets() == [2, 4] and not panel.badges.all_button.isChecked()
    panel.badges.dots[p.order.index(6)].clicked.emit(NONE)
    assert win.selection.channels == [2, 4, 6] and win.channels.rows[6][0].property("card") == "selected"
    panel.strength.slider.setValue(50)
    wait_idle(qtbot, win)
    assert [g for g, e in enumerate(p.alpha_edits) if e.strength == 50] == [2, 4, 6]
    assert len(win.undo_stack) == 1
    panel.badges.all_button.click()
    assert not win.selection and win._targets() == list(range(p.num_groups))
    assert panel.badges.all_button.isChecked()
    win.undo()
    assert not p.alpha_edited and not panel.strength.value_label.text() == "mixed"


def test_dimming_returns_when_the_panel_closes(win, qtbot):
    win._on_channel_clicked(2, NONE)
    win.show_alpha_panel()
    wait_idle(qtbot, win)
    win.alpha_panel.hide()
    wait_idle(qtbot, win)
    assert not win.viewport.panes["Original"].view.overlay.pixmap().isNull()


def test_single_colors_are_deselected(win):
    win._on_colors_clicked(np.array([0]), NONE)
    win.show_alpha_panel()
    assert not win.selection and len(win._targets()) == win.project.num_groups


def test_mixed_values(win, qtbot):
    p = win.project
    p.set_alpha_edit([1], strength=30, contrast=20)
    p.set_alpha_edit([3], invert=True)
    win.refresh()
    win.show_alpha_panel()
    panel = win.alpha_panel
    assert panel.strength.value_label.text() == panel.contrast.value_label.text() == "mixed"
    assert panel.invert.text() == "Invert (mixed)" and not panel.invert.isChecked()
    panel.strength.slider.setSliderDown(True)
    panel.strength.slider.setValue(60)                    # dragging shows the value
    assert panel.strength.value_label.text() == "60%" and p.alpha_edits[1].strength == 30
    wait_idle(qtbot, win)
    panel.strength.slider.setSliderDown(False)
    wait_idle(qtbot, win)
    assert {e.strength for e in p.alpha_edits} == {60}
    assert p.alpha_edits[1].contrast == 20 and p.alpha_edits[3].invert       # kept
    panel.invert.click()
    assert all(e.invert for e in p.alpha_edits) and panel.invert.text() == "Invert"


def test_preview_and_reset_only_for_the_lit_channels(win, qtbot):
    p = win.project
    p.set_alpha_edit(strength=50)
    win._on_channel_clicked(2, NONE)
    win.show_alpha_panel()
    x = [int(np.flatnonzero(group_map(p)[0] == g)[0]) for g in (2, 3)]
    panel = win.alpha_panel
    panel.strength.slider.setSliderDown(True)
    panel.strength.slider.setValue(0)
    wait_idle(qtbot, win)
    image = win.viewport.panes["Original"].view.item.pixmap().toImage()
    assert [image.pixelColor(i, 5).alpha() for i in x] == [0, 75]            # a preview...
    assert p.alpha_edits[2].strength == 50                                   # ...not an edit
    panel.strength.slider.setSliderDown(False)
    wait_idle(qtbot, win)
    panel.reset_button.click()
    assert p.alpha_edits[2] == NO_ALPHA_EDIT and p.alpha_edits[3] == AlphaEdit(50)
    assert win.view_tools.alpha_button.text() == "Alpha edits*" and win.is_unsaved()


def test_panel_stays_inside_and_lists_every_channel(win):
    win.prefs.ui_percent = 120
    win.apply_preferences()
    win.show_alpha_panel()
    panel = win.alpha_panel
    assert len(panel.badges.dots) == len(palette.SLOT_KEYS)
    for w in (*panel.badges.dots, panel.badges.all_button):
        assert panel.badges.rect().contains(w.geometry())
