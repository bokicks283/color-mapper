"""Tests for image input/output: any image mode and size, export file types.

Covers:
- loading every Pillow mode (16-bit, float, palette, grayscale, CMYK...)
  as correct 8-bit RGBA,
- images Pillow would refuse as "too big", and tiny/odd images,
- the memory-saving code paths giving exactly the same answers as the
  simple ones,
- exporting the mask as PNG, TGA, BMP or TIFF, and the CLI's --format flag.

All images are generated in code (no real game art in the repo).
"""

import json

import numpy as np
import pytest
from PIL import Image

from colormask_mapper import cli, core
from colormask_mapper.core import IMAGE_FORMATS, ColorMaskProject, Settings, image_to_rgba8
from conftest import TWELVE, make_stripes


def noisy_image(w=40, h=30, seed=1, alpha=None) -> Image.Image:
    """Many colors with lots of neighbor contrast (exercises every path)."""
    rng = np.random.default_rng(seed)
    arr = np.empty((h, w, 4), dtype=np.uint8)
    arr[..., :3] = rng.integers(0, 6, (h, w, 3)) * 40 + 20
    arr[..., 3] = 255 if alpha is None else alpha
    return Image.fromarray(arr, "RGBA")


# ---------------------------------------------------------------------------
# Loading: image modes
# ---------------------------------------------------------------------------

def test_16bit_grayscale_is_scaled_not_clipped():
    # Pillow's own convert("RGBA") would clip these to 255 (all white).
    values = np.array([[0, 257 * 64, 257 * 128, 65535]], dtype=np.uint16)
    rgba = image_to_rgba8(Image.fromarray(values))          # mode I;16
    assert list(rgba[0, :, 0]) == [0, 64, 128, 255]
    assert (rgba[..., 0] == rgba[..., 1]).all() and (rgba[..., 3] == 255).all()


def test_16bit_png_file_loads_scaled(tmp_path):
    values = np.full((4, 4), 257 * 200, dtype=np.uint16)
    Image.fromarray(values).save(tmp_path / "gray16.png")
    proj = ColorMaskProject.from_file(tmp_path / "gray16.png")
    assert [tuple(c) for c in proj.colors] == [(200, 200, 200)]


def test_float_image_in_0_to_1_is_scaled():
    values = np.array([[0.0, 0.5, 1.0]], dtype=np.float32)
    rgba = image_to_rgba8(Image.fromarray(values))          # mode F
    assert list(rgba[0, :, 0]) == [0, 128, 255]


@pytest.mark.parametrize("mode", ["RGB", "L", "LA", "P", "CMYK", "1", "RGBA"])
def test_common_modes_load(mode):
    img = make_stripes(TWELVE).convert(mode)
    proj = ColorMaskProject(img)
    proj.auto_group()
    assert proj.rgba.shape == (10, 72, 4) and proj.rgba.dtype == np.uint8
    assert 1 <= proj.num_groups <= 8


def test_palette_transparency_is_kept():
    img = Image.new("P", (4, 1))
    img.putpalette([255, 0, 0, 0, 0, 255] + [0] * 762)
    img.putdata([0, 0, 1, 1])
    img.info["transparency"] = 1                 # palette index 1 is see-through
    rgba = image_to_rgba8(img)
    assert list(rgba[0, :, 3]) == [255, 255, 0, 0]


# ---------------------------------------------------------------------------
# Loading: size limits and odd shapes
# ---------------------------------------------------------------------------

def test_images_over_pillows_size_limit_still_open(tmp_path, monkeypatch):
    # Pretend Pillow's "decompression bomb" limit is tiny; our loader must
    # still open the file and put the limit back afterwards.
    make_stripes(TWELVE).save(tmp_path / "big.png")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)
    with pytest.raises(Image.DecompressionBombError):
        Image.open(tmp_path / "big.png")         # what plain Pillow does
    proj = ColorMaskProject.from_file(tmp_path / "big.png")
    assert (proj.width, proj.height) == (72, 10)
    assert Image.MAX_IMAGE_PIXELS == 10          # restored


def test_empty_image_gives_clear_error():
    with pytest.raises(ValueError, match="empty"):
        ColorMaskProject(Image.new("RGBA", (0, 0)))


@pytest.mark.parametrize("size", [(1, 1), (1, 7), (9, 1)])
def test_tiny_images_work_end_to_end(size, tmp_path):
    img = noisy_image(*size)
    proj = ColorMaskProject(img)
    proj.auto_group()
    proj.fidelity_text()
    paths = proj.export(tmp_path)
    assert Image.open(paths["mask"]).size == size


def test_fully_transparent_image_works(tmp_path):
    proj = ColorMaskProject(noisy_image(alpha=0))
    proj.auto_group()
    assert proj.fidelity_report()["edges_kept"] == 1.0     # nothing counted, nothing lost
    proj.export(tmp_path)


# ---------------------------------------------------------------------------
# The memory-saving paths give the same answers as the simple ones
# ---------------------------------------------------------------------------

def test_lookup_table_unique_matches_numpy_unique(monkeypatch):
    img = noisy_image()
    simple = ColorMaskProject(img)
    monkeypatch.setattr(core, "LOOKUP_UNIQUE_MIN_PIXELS", 0)   # force the table
    table = ColorMaskProject(img)
    assert np.array_equal(simple.colors, table.colors)
    assert np.array_equal(simple.inverse, table.inverse)
    assert table.inverse.dtype == np.int32


def test_band_walk_matches_compact_pairs(monkeypatch):
    # Transparent corner so the "counted" check is exercised too.
    alpha = np.full((30, 40), 255, dtype=np.uint8)
    alpha[:5, :5] = 0
    img = noisy_image(alpha=alpha)
    compact = ColorMaskProject(img)
    compact.auto_group(k=5)

    # Bands of a single row each, and no compact pair list.
    monkeypatch.setattr(core, "ROW_CHUNK_PIXELS", 1)
    monkeypatch.setattr(core, "COMPACT_PAIRS_MAX_COLORS", 0)
    banded = ColorMaskProject(img)
    banded.auto_group(k=5)

    assert np.array_equal(compact.labels, banded.labels)
    assert compact.fidelity_report() == banded.fidelity_report()
    for x, y in zip(compact._touch_pairs(), banded._touch_pairs()):
        assert np.array_equal(x, y)


def test_neighbor_pairs_cover_every_pair_once(monkeypatch):
    monkeypatch.setattr(core, "ROW_CHUNK_PIXELS", 3)   # bands smaller than a row
    img = make_stripes([(i * 20, 0, 0) for i in range(12)], stripe=1, height=5)
    proj = ColorMaskProject(img)
    # 12 one-pixel stripes, 5 rows: 11 differing horizontal pairs per row,
    # and vertical pairs are all the same color.
    assert sum(len(a) for a, _ in proj._iter_neighbor_pairs()) == 11 * 5


# ---------------------------------------------------------------------------
# Export file types
# ---------------------------------------------------------------------------

def stripes_with_transparency() -> Image.Image:
    alpha = np.full((10, 72), 255, dtype=np.uint8)
    alpha[:, :6] = 0                              # first stripe see-through
    return make_stripes(TWELVE, alpha=alpha)


@pytest.mark.parametrize("fmt", list(IMAGE_FORMATS))
@pytest.mark.parametrize("transparent", [False, True])
def test_every_format_round_trips_exactly(fmt, transparent, tmp_path):
    if fmt == "bmp" and transparent:
        pytest.skip("BMP can't store alpha; covered by its own test")
    img = stripes_with_transparency() if transparent else make_stripes(TWELVE)
    proj = ColorMaskProject(img, Settings(alpha_threshold=1))
    proj.auto_group()
    paths = proj.export(tmp_path, image_format=fmt, save_reconstruction=True)
    ext = IMAGE_FORMATS[fmt][0]
    assert paths["mask"].name == f"image_mask{ext}"
    assert paths["reconstruction"].name == f"image_reconstruction{ext}"

    want = np.asarray(proj.render_mask())
    with Image.open(paths["mask"]) as saved:
        got = np.asarray(saved.convert("RGBA"))
    assert np.array_equal(got[..., :3], want[..., :3])
    assert np.array_equal(got[..., 3], want[..., 3])


def test_tga_is_rgb_when_opaque_rgba_when_transparent(tmp_path):
    opaque = ColorMaskProject(make_stripes(TWELVE))
    opaque.auto_group()
    see_through = ColorMaskProject(stripes_with_transparency())
    see_through.auto_group()
    with Image.open(opaque.export(tmp_path / "a", image_format="tga")["mask"]) as im:
        assert (im.format, im.mode) == ("TGA", "RGB")
    with Image.open(see_through.export(tmp_path / "b", image_format="tga")["mask"]) as im:
        assert (im.format, im.mode) == ("TGA", "RGBA")


def test_tga_rle_is_lossless(tmp_path):
    proj = ColorMaskProject(make_stripes(TWELVE))
    proj.auto_group()
    path = proj.export(tmp_path, image_format="tga", tga_rle=True)["mask"]
    with Image.open(path) as im:
        assert im.info.get("compression") == "tga_rle"
        assert np.array_equal(np.asarray(im.convert("RGBA")), np.asarray(proj.render_mask()))


def test_bmp_with_transparency_refuses_and_writes_nothing(tmp_path):
    proj = ColorMaskProject(stripes_with_transparency())
    proj.auto_group()
    with pytest.raises(ValueError, match="BMP can't store transparency"):
        proj.export(tmp_path / "out", image_format="bmp")
    assert not (tmp_path / "out").exists()
    # With Ignore Alpha the mask is opaque, so BMP is fine.
    proj.set_alpha_options(ignore_alpha=True)
    proj.export(tmp_path / "out", image_format="bmp")


def test_unknown_format_is_rejected_and_settings_unchanged(tmp_path):
    proj = ColorMaskProject(make_stripes(TWELVE))
    proj.auto_group()
    with pytest.raises(ValueError, match="image_format"):
        proj.export(tmp_path, image_format="jpg")
    assert proj.settings.image_format == "png"
    with pytest.raises(ValueError):
        Settings(image_format="webp").validate()


def test_reports_name_the_mask_file_and_project_remembers_format(tmp_path):
    proj = ColorMaskProject(make_stripes(TWELVE))
    proj.auto_group()
    paths = proj.export(tmp_path, image_format="TGA")      # case doesn't matter
    rep = json.loads(paths["colors_json"].read_text())
    assert rep["mask_file"] == "image_mask.tga"
    assert "Mask: image_mask.tga" in paths["colors_txt"].read_text()

    again = ColorMaskProject(make_stripes(TWELVE))
    again.apply_project(paths["project"])
    assert again.settings.image_format == "tga"


def test_old_projects_default_to_png(tmp_path):
    proj = ColorMaskProject(make_stripes(TWELVE))
    proj.auto_group()
    data = proj.project_dict()
    del data["settings"]["image_format"]             # as written by v0.2.0
    again = ColorMaskProject(make_stripes(TWELVE))
    again.apply_project(data)
    assert again.settings.image_format == "png"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def test_cli_format_flag(tmp_path, capsys):
    src = tmp_path / "crate.png"
    make_stripes(TWELVE).save(src)
    out = tmp_path / "out"
    assert cli.main([str(src), "-o", str(out), "--format", "tga", "--reconstruction"]) == 0
    assert (out / "crate_mask.tga").exists() and (out / "crate_reconstruction.tga").exists()
    assert "crate_mask.tga" in capsys.readouterr().out
    # The new mask must not be picked up as an input by a later batch run.
    assert cli.collect_images([out]) == []


def test_cli_rejects_lossy_format(tmp_path):
    src = tmp_path / "crate.png"
    make_stripes(TWELVE).save(src)
    with pytest.raises(SystemExit) as exc:
        cli.main([str(src), "--format", "jpg"])
    assert exc.value.code == 2


def test_cli_reports_bmp_alpha_problem_per_image(tmp_path, capsys):
    src = tmp_path / "sign.png"
    stripes_with_transparency().save(src)
    assert cli.main([str(src), "-o", str(tmp_path / "o"), "--format", "bmp"]) == 1
    assert "BMP can't store transparency" in capsys.readouterr().err
