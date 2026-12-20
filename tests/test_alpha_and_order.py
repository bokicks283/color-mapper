"""Engine tests for what alpha can mean, the opacity of channel colors, the
display order of channels, and the names of exported files."""

import json

import numpy as np
import pytest
from PIL import Image

from colormask_mapper import cli, palette
from colormask_mapper.core import ColorMaskProject, Settings
from conftest import TWELVE, make_stripes


def ramp() -> Image.Image:
    """Stripes whose alpha goes from 0 to 255 down the image."""
    alpha = np.repeat(np.linspace(0, 255, 32).astype(np.uint8)[:, None], 72, axis=1)
    return make_stripes(TWELVE, height=32, alpha=alpha)


def project(image=None, **settings) -> ColorMaskProject:
    p = ColorMaskProject(image or make_stripes(TWELVE), Settings(**settings))
    p.auto_group()
    return p


def alpha_of(image: Image.Image) -> np.ndarray:
    return np.asarray(image)[..., 3]


# ------------------------------------------------------------- alpha modes ------

def test_data_mode_counts_everything_and_copies_the_alpha(tmp_path):
    image = ramp()
    p = project(image, alpha_mode="data")
    p.set_alpha_edit(strength=50, invert=True)                                    # edits don't apply
    assert p.total_counted == p.width * p.height and not p.alpha_edited
    paths = p.export(tmp_path, stem="t", save_reconstruction=True)
    assert np.array_equal(alpha_of(Image.open(paths["mask"])), alpha_of(image))
    assert (alpha_of(Image.open(paths["reconstruction"])) == 255).all()           # not transparency
    with pytest.raises(ValueError, match="BMP"):
        p.export(tmp_path, stem="t", image_format="bmp")


def test_alpha_edits_survive_a_visit_to_another_mode():
    p = project(ramp())
    p.set_alpha_edit(strength=50)
    before = p.alpha_channel().copy()
    p.set_alpha_options(mode="data")
    assert np.array_equal(p.alpha_channel(), p.rgba[..., 3])
    p.set_alpha_options(mode="transparency")
    assert np.array_equal(p.alpha_channel(), before)
    with pytest.raises(ValueError, match="alpha_mode"):
        p.set_alpha_options(mode="nonsense")


@pytest.mark.parametrize("mode, flag", [("ignore", True), ("data", False), ("transparency", False)])
def test_files_keep_the_old_setting_too(tmp_path, mode, flag):
    p = project(ramp(), alpha_mode=mode)
    saved = p.save_project(tmp_path / "p.cmproj.json") or tmp_path / "p.cmproj.json"
    data = json.loads((tmp_path / "p.cmproj.json").read_text(encoding="utf-8"))
    assert data["settings"]["ignore_alpha"] is flag and data["settings"]["alpha_mode"] == mode
    del data["settings"]["alpha_mode"]                    # as version 0.2.0 wrote it
    for g in data["groups"]:
        del g["output_alpha"], g["position"]
    (tmp_path / "old.json").write_text(json.dumps(data), encoding="utf-8")
    q = project(ramp())
    q.apply_project(tmp_path / "old.json")
    assert q.settings.alpha_mode == ("ignore" if flag else "transparency"), saved
    assert q.output_alpha == [255] * q.num_groups and q.order == list(range(q.num_groups))


def test_cli_alpha_data(tmp_path):
    ramp().save(tmp_path / "t.png")
    assert cli.main([str(tmp_path / "t.png"), "--alpha-data"]) == 0
    assert np.array_equal(alpha_of(Image.open(tmp_path / "t_mask.png")), alpha_of(ramp()))
    with pytest.raises(SystemExit):
        cli.main([str(tmp_path / "t.png"), "--alpha-data", "--ignore-alpha"])


def test_alpha_per_color():
    alpha = np.full((10, 72), 255, dtype=np.uint8)
    alpha[:5, :6] = 101                                   # half of the first stripe
    alpha[:, 6:12] = 0                                    # the second one is invisible
    alpha[0, 12:18] = 0                                   # below the cutoff: left out
    p = project(make_stripes(TWELVE, alpha=alpha))
    first, second, third = (np.array([p.color_at_pixel(x, 9)]) for x in (1, 7, 13))
    assert p.alpha_of(first) == (178, 101, 255)
    assert p.alpha_of(second) == (0, 0, 0)
    assert p.alpha_of(third) == (255, 255, 255)
    assert p.alpha_of(np.concatenate([first, third]))[1:] == (101, 255)
    p.set_alpha_options(mode="data")
    assert p.alpha_of(first) == (255, 255, 255)           # shown solid


# ----------------------------------------------------------------- opacity ------

def test_opacity_in_files_and_images(tmp_path):
    p = project()
    plain = p.render_mask().tobytes()
    solid_txt = p.colors_text()
    g = p.group_slot.index("R")
    p.set_output_alpha(g, 0x66)
    assert p.is_output_edited(g) and not p.is_color_edited(g)
    in_g = (p.labels == g)[p.inverse].reshape(p.height, p.width)
    recon = alpha_of(p.render_reconstruction())
    assert (recon[in_g] == 0x66).all() and (recon[~in_g] == 255).all()
    assert p.render_mask().tobytes() == plain              # only on request
    with_it = p.render_mask(with_opacity=True)
    assert (alpha_of(with_it)[in_g] == 0x66).all()
    code = "#" + palette.rgb_to_hex(p.output_rgb(g))
    changed = [(a, b) for a, b in zip(solid_txt.splitlines(), p.colors_text().splitlines()) if a != b]
    assert len(changed) == 1 and code + "66" in changed[0][1]
    assert [s["alpha"] for s in p.colors_report()["slots"] if s["slot"] == "R"] == [0x66]
    p.set_alpha_options(mode="data")                       # never touches other data
    assert p.render_mask(with_opacity=True).tobytes() == plain


def test_opacity_multiplies_the_textures_alpha():
    p = project(ramp())
    p.set_output_alpha(0, 128)
    in_g = (p.labels == 0)[p.inverse].reshape(p.height, p.width)
    want = np.round(alpha_of(ramp())[in_g] * (128 / 255))
    assert np.abs(alpha_of(p.render_reconstruction())[in_g] - want).max() <= 1


def test_opacity_undo_save_load_and_reset(tmp_path):
    p = project()
    before = p.snapshot()
    p.set_output_alpha(1, 40)
    p.save_project(tmp_path / "p.cmproj.json")
    q = project()
    q.apply_project(tmp_path / "p.cmproj.json")
    assert q.output_alpha == p.output_alpha
    q.reset_output(1)
    assert q.output_alpha == [255] * q.num_groups
    p.restore(before)
    assert p.output_alpha == [255] * p.num_groups
    q.set_output_alpha(0, 3)
    q.auto_group()
    assert q.output_alpha == [255] * q.num_groups


# ------------------------------------------------------------------- order ------

def test_order_changes_nothing_that_is_exported(tmp_path):
    p = project()
    a = p.export(tmp_path / "a", stem="t", save_reconstruction=True, save_project=False)
    p.move_group(0, 5)
    p.move_group(3, 0)
    assert p.order[0] == 3 and sorted(p.order) == list(range(8))
    b = p.export(tmp_path / "b", stem="t", save_reconstruction=True, save_project=False)
    assert all(a[k].read_bytes() == b[k].read_bytes() for k in a)


def test_order_follows_edits(tmp_path):
    p = project(k=6)
    p.move_group(5, 0)
    assert p.order == [5, 0, 1, 2, 3, 4]
    g = next(g for g in range(6) if len(p.group_members(g)) > 1)
    place = p.order.index(g)
    new = p.split_group(g)
    assert p.order[place:place + 2] == [g, new]            # right below
    slots = [p.group_slot[g] for g in p.order]
    p.merge_many([p.order[2], p.order[0]])                 # keeps the target's place
    assert [p.group_slot[g] for g in p.order] == slots[1:]
    p.save_project(tmp_path / "p.cmproj.json")
    q = project()
    q.apply_project(tmp_path / "p.cmproj.json")
    assert [q.group_slot[g] for g in q.order] == slots[1:]
    q.auto_group()
    assert q.order == list(range(q.num_groups))


# ------------------------------------------------------------ export names ------

def test_export_with_own_names(tmp_path):
    make_stripes(TWELVE).save(tmp_path / "crate.png")
    p = ColorMaskProject.from_file(tmp_path / "crate.png", Settings())
    p.auto_group()
    paths = p.export(tmp_path, names={"mask": "T_Crate_ID"}, save_project=False)
    assert {f.name for f in paths.values()} == {"T_Crate_ID.png", "crate_colors.txt", "crate_colors.json"}
    assert "T_Crate_ID.png" in paths["colors_txt"].read_text(encoding="utf-8")
    assert json.loads(paths["colors_json"].read_text(encoding="utf-8"))["mask_file"] == "T_Crate_ID.png"


@pytest.mark.parametrize("names, problem", [
    ({"mask": "  "}, "needs a name"), ({"mask": "a/b"}, "can't contain /"),
    ({"mask": "con.x"}, "Windows"), ({"mask": "A", "reconstruction": "a"}, "Two files"),
    ({"mask": "Crate"}, "original texture"),
])
def test_bad_export_names_write_nothing(tmp_path, names, problem):
    make_stripes(TWELVE).save(tmp_path / "crate.png")
    p = ColorMaskProject.from_file(tmp_path / "crate.png", Settings())
    p.auto_group()
    with pytest.raises(ValueError, match=problem):
        p.export(tmp_path, names=names, save_reconstruction=True)
    assert [f.name for f in tmp_path.iterdir()] == ["crate.png"]


# ------------------------------------------------------------- color codes ------

@pytest.mark.parametrize("style, solid, faded", [
    ("hex", "B64131", "B6413166"), ("#hex", "#B64131", "#B6413166"),
    ("hexa", "B64131FF", "B6413166"), ("#hexa", "#B64131FF", "#B6413166")])
def test_color_codes(style, solid, faded):
    rgb = (0xB6, 0x41, 0x31)
    assert palette.CODE_STYLES[style] == solid == palette.color_code(rgb, 255, style)
    assert palette.color_code(rgb, 0x66, style) == faded
    assert palette.hex_to_rgba(solid) == (*rgb, 255) and palette.hex_to_rgba(faded) == (*rgb, 0x66)


@pytest.mark.parametrize("text", ["", "12345", "1234567", "GG0000", "112233GG", "112233445"])
def test_bad_color_codes(text):
    with pytest.raises(ValueError):
        palette.hex_to_rgba(text)
