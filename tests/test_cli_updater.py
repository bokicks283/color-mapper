"""Tests for cli.py (end-to-end on temp files) and updater.py (no network)."""

import hashlib
import io
import json

import numpy as np
import pytest
from PIL import Image

from color_mapper import __version__, cli, updater
from color_mapper.core import read_project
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
                 "crate_reconstruction.png", "crate.cmap"):
        assert (out / name).exists(), name
    printed = capsys.readouterr().out
    assert "[OK]" in printed
    assert "detail kept" in printed                 # the fidelity line
    rep = json.loads((out / "crate_colors.json").read_text())
    assert sum(s["used"] for s in rep["slots"]) == 5
    assert set(rep["fidelity"]) == {"mean_delta_e", "p95_delta_e", "detail_kept", "contrast_kept"}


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
    proj = read_project(out / "crate.cmap")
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
    cli.main([str(texture), "-o", str(out2), "--mapping", str(out1 / "crate.cmap")])
    m1 = np.asarray(Image.open(out1 / "crate_mask.png"))
    m2 = np.asarray(Image.open(out2 / "crate_mask.png"))
    assert np.array_equal(m1, m2)


def test_cli_prints_the_colors_it_exports(texture, tmp_path, capsys):
    """A mapping with a picked channel color: the summary shows that color too."""
    out = tmp_path / "a"
    cli.main([str(texture), "-o", str(out)])
    project = tmp_path / "crate.cmproj.json"                  # a project from before 1.0
    data = read_project(out / "crate.cmap")
    data["groups"] = data.pop("channels")
    data["groups"][0]["output_hex"] = "123456"
    project.write_text(json.dumps(data))
    capsys.readouterr()
    cli.main([str(texture), "-o", str(tmp_path / "b"), "--mapping", str(project)])
    assert "#123456" in capsys.readouterr().out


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


# --- installing an update ----------------------------------------------------

NEW = b"the new program" * 50_000


@pytest.fixture
def exe(tmp_path):
    path = tmp_path / "ColorMapper.exe"
    path.write_bytes(b"the old program")
    return path


def release(payload=NEW, checksum=None):
    """An UpdateInfo and a fake "internet" that serves its files."""
    info = updater.UpdateInfo("9.0.0", "https://example/r", "", "https://example/exe",
                              "https://example/sha")
    checksum = checksum or hashlib.sha256(payload).hexdigest()

    def opener(url):
        body = payload if url == info.exe_url else f"{checksum}  ColorMapper.exe\n".encode()
        resp = io.BytesIO(body)
        resp.headers = {"Content-Length": str(len(body))}      # type: ignore[attr-defined]
        return resp
    return info, opener


def test_update_info_finds_the_files():
    assets = [{"name": n, "browser_download_url": "https://example/" + n}
              for n in (updater.EXE_NAME, updater.CHECKSUM_NAME, "other.zip")]
    info = updater.check_for_update(fetch=lambda timeout: {"tag_name": "v99.0.0", "assets": assets})
    assert info is not None and info.exe_url.endswith(".exe") and info.checksum_url.endswith(".sha256")


def test_download_install_clean_up(exe):
    info, opener = release()
    seen = []
    new = updater.download(info, exe, lambda done, total: seen.append((done, total)) or True, opener)
    assert seen[-1] == (len(NEW), len(NEW)) and exe.read_bytes() == b"the old program"
    updater.install(new, exe)
    assert exe.read_bytes() == NEW
    old = exe.with_name("ColorMapper.old.exe")
    assert old.read_bytes() == b"the old program"
    updater.clean_up(exe)
    assert [f.name for f in exe.parent.iterdir()] == [exe.name]


@pytest.mark.parametrize("checksum, go_on, message", [
    ("0" * 64, True, "damaged"), ("garbage", True, "checksum file"), (None, False, "Cancelled")])
def test_bad_download_leaves_nothing_behind(exe, checksum, go_on, message):
    info, opener = release(checksum=checksum)
    with pytest.raises(updater.UpdateError, match=message):
        updater.download(info, exe, lambda *_a: go_on, opener)
    assert [f.name for f in exe.parent.iterdir()] == [exe.name]


def test_failed_swap_puts_the_old_program_back(exe):
    new = exe.with_name("ColorMapper.new.exe")
    new.write_bytes(NEW)

    def rename(a, b):
        if a == new:
            raise PermissionError("locked")
        a.rename(b)
    with pytest.raises(updater.UpdateError, match="locked"):
        updater.install(new, exe, rename=rename)
    assert exe.read_bytes() == b"the old program"
    assert [f.name for f in exe.parent.iterdir()] == [exe.name]


def test_undo_install(exe):
    new = exe.with_name("ColorMapper.new.exe")
    new.write_bytes(NEW)
    updater.install(new, exe)
    updater.undo_install(exe)
    assert exe.read_bytes() == b"the old program"


def test_a_program_that_does_not_start_is_rejected(exe):
    with pytest.raises(updater.UpdateError):
        updater.test_run(exe, "9.0.0")               # not a real program
    assert not exe.exists()                          # (it gets the new file, which is thrown away)


def test_when_self_update_is_impossible(exe, monkeypatch):
    info, _opener = release()
    assert updater.why_not_here(info, exe) == ""
    assert "source" in updater.why_not_here(info, None)
    assert "checksum" in updater.why_not_here(
        updater.UpdateInfo("9.0.0", "", "", "https://example/exe", ""), exe)

    def denied(**_kwargs):
        raise PermissionError
    monkeypatch.setattr(updater.tempfile, "TemporaryFile", denied)
    assert "read-only" in updater.why_not_here(info, exe)
