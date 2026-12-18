"""Tests for cli.py (end-to-end on temp files) and updater.py (no network)."""

import json

import numpy as np
import pytest
from PIL import Image

from colormask_mapper import __version__, cli, updater
from conftest import TWELVE, make_stripes


@pytest.fixture
def texture(tmp_path):
    path = tmp_path / "crate.png"
    make_stripes(TWELVE).save(path)
    return path


def test_cli_single_file(texture, tmp_path, capsys):
    out = tmp_path / "out"
    assert cli.main([str(texture), "-o", str(out), "-k", "5", "--reconstruction"]) == 0
    for name in ("crate_mask.png", "crate_colors.json", "crate_colors.txt",
                 "crate_reconstruction.png", "crate.cmproj.json"):
        assert (out / name).exists(), name
    printed = capsys.readouterr().out
    assert "[OK]" in printed
    assert "detail kept" in printed                 # the fidelity line
    rep = json.loads((out / "crate_colors.json").read_text())
    assert sum(s["used"] for s in rep["slots"]) == 5
    assert set(rep["fidelity"]) == {"mean_delta_e", "p95_delta_e", "edges_kept", "contrast_kept"}


@pytest.mark.parametrize("flag", ["--channels", "--groups"])   # --groups: old name, still works
def test_cli_channels_flag(texture, tmp_path, capsys, flag):
    out = tmp_path / "out"
    assert cli.main([str(texture), "-o", str(out), flag, "3"]) == 0
    assert "3 channels, auto-assigned" in capsys.readouterr().out


def test_cli_help_says_channels(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    text = capsys.readouterr().out
    assert "--channels" in text and "--groups" not in text


def test_cli_detail_balance_is_saved(texture, tmp_path):
    out = tmp_path / "out"
    assert cli.main([str(texture), "-o", str(out), "--detail-balance", "2.5"]) == 0
    proj = json.loads((out / "crate.cmproj.json").read_text())
    assert proj["settings"]["detail_balance"] == 2.5


def test_cli_rejects_negative_detail_balance(texture):
    with pytest.raises(SystemExit):
        cli.main([str(texture), "--detail-balance", "-1"])


def test_cli_batch_folder_skips_outputs(texture, tmp_path):
    # First run writes crate_mask.png next to the input...
    assert cli.main([str(texture)]) == 0
    # ...a second batch run over the folder must not process that mask.
    assert cli.collect_images([texture.parent]) == [texture]


def test_cli_mapping_reapply(texture, tmp_path):
    out1, out2 = tmp_path / "a", tmp_path / "b"
    cli.main([str(texture), "-o", str(out1)])
    cli.main([str(texture), "-o", str(out2), "--mapping", str(out1 / "crate.cmproj.json")])
    m1 = np.asarray(Image.open(out1 / "crate_mask.png"))
    m2 = np.asarray(Image.open(out2 / "crate_mask.png"))
    assert np.array_equal(m1, m2)


def test_cli_ignore_alpha(tmp_path):
    arr = np.asarray(make_stripes(TWELVE)).copy()
    arr[..., 3] = 0                                   # fully transparent image
    path = tmp_path / "ghost.png"
    Image.fromarray(arr, "RGBA").save(path)
    assert cli.main([str(path), "--ignore-alpha"]) == 0
    assert (np.asarray(Image.open(tmp_path / "ghost_mask.png"))[..., 3] == 255).all()


def test_cli_alpha_options_are_exclusive(texture):
    with pytest.raises(SystemExit):
        cli.main([str(texture), "--ignore-alpha", "--alpha-threshold", "4"])


def test_cli_rejects_bad_k(texture):
    with pytest.raises(SystemExit):
        cli.main([str(texture), "-k", "12"])


def test_cli_no_inputs_shows_help(capsys):
    assert cli.main([]) == 2
    assert "usage" in capsys.readouterr().out


# --- updater -----------------------------------------------------------------

def test_version_parsing_and_comparison():
    assert updater.parse_version("v1.10.2") == (1, 10, 2)
    assert updater.is_newer("1.10.0", "1.9.9")
    assert not updater.is_newer("v1.2", "1.2.0")
    assert not updater.is_newer("0.0.1", "0.1.0")


def test_check_for_update_with_fake_fetch():
    newer = lambda timeout: {"tag_name": "v99.0.0", "html_url": "https://example/r", "body": "notes"}
    same = lambda timeout: {"tag_name": f"v{__version__}"}
    info = updater.check_for_update(fetch=newer)
    assert info is not None          # also tells the type checker info isn't None below
    assert info.latest_version == "99.0.0" and info.url == "https://example/r"
    assert updater.check_for_update(fetch=same) is None
