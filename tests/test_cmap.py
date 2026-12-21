"""Tests for .cmap project files, opening them by double-click, and telling
Windows about them."""

import json
import sys
import zipfile

import numpy as np
import pytest
from PIL import Image

from color_mapper import __main__ as entry
from color_mapper import updater
from color_mapper.core import (FORMAT, ColorMapProject, ProjectError, Settings, TextureFile,
                               read_project)
from color_mapper.ui import file_types
from conftest import TWELVE, make_stripes
from test_ui_round3 import NONE, open_image, wait_idle, win  # noqa: F401


@pytest.fixture
def texture(tmp_path):
    path = tmp_path / "crate.png"
    make_stripes(TWELVE, alpha=200).save(path)
    return path


def edited(path) -> ColorMapProject:
    p = ColorMapProject.from_file(path, Settings(k=5))
    p.auto_group()
    p.set_output_color(1, (9, 8, 7))
    p.set_output_alpha(2, 100)
    p.set_alpha_edit([0], strength=60, invert=True)
    p.move_group(3, 0)
    return p


def same(a: ColorMapProject, b: ColorMapProject) -> None:
    assert np.array_equal(a.labels, b.labels) and a.group_slot == b.group_slot
    assert a.output_colors == b.output_colors and a.output_alpha == b.output_alpha
    assert a.alpha_edits == b.alpha_edits and a.order == b.order and a.settings == b.settings
    assert np.array_equal(a.rgba, b.rgba)


# ----------------------------------------------------------- the file ------

def test_save_and_open(texture, tmp_path):
    p = edited(texture)
    path = tmp_path / "work" / "mine.cmap"
    path.parent.mkdir()
    p.save_project(path)
    with zipfile.ZipFile(path) as z:
        assert sorted(z.namelist()) == ["project.json", "texture/crate.png"]
        assert z.read("texture/crate.png") == texture.read_bytes()       # its own bytes
        assert z.getinfo("texture/crate.png").compress_type == zipfile.ZIP_STORED
        data = json.loads(z.read("project.json"))
    assert data["format"] == FORMAT and data["tool"] == "color-mapper"
    assert data["texture"] == "crate.png" and str(tmp_path) not in json.dumps(data)   # no folders
    assert "channels" in data and "groups" not in data
    assert data["settings"]["channel_count"] == 5 and "k" not in data["settings"]
    assert "ignore_alpha" not in data["settings"]
    texture.unlink()                                      # it doesn't need the texture anymore
    again = ColorMapProject.open_project(path)
    same(again, p)
    assert again.source_path == path.parent / "crate.png"     # exports go next to the project


@pytest.mark.parametrize("name, mode", [("deep.png", "I;16"), ("crate.tga", "RGBA")])
def test_texture_bytes_are_kept(tmp_path, name, mode):
    path = tmp_path / name
    if mode == "I;16":
        Image.fromarray((np.arange(64 * 32).reshape(32, 64) * 31).astype(np.uint16)).save(path)
    else:
        make_stripes(TWELVE).save(path)
    p = ColorMapProject.from_file(path)
    p.auto_group()
    p.save_project(tmp_path / "p.cmap")
    with zipfile.ZipFile(tmp_path / "p.cmap") as z:
        assert z.read(f"texture/{name}") == path.read_bytes()
        packed = z.getinfo(f"texture/{name}").compress_type == zipfile.ZIP_DEFLATED
        assert packed == name.endswith(".tga")                # only what isn't compressed yet
    same(ColorMapProject.open_project(tmp_path / "p.cmap"), p)


def test_changed_texture_goes_in_as_the_app_sees_it(texture, tmp_path):
    p = edited(texture)
    make_stripes(TWELVE[:3]).save(texture)                    # changed after opening
    p.save_project(tmp_path / "p.cmap")
    again = ColorMapProject.open_project(tmp_path / "p.cmap")
    same(again, p)


def test_saving_over_itself(texture, tmp_path):
    p = edited(texture)
    path = tmp_path / "p.cmap"
    p.save_project(path)
    texture.unlink()
    again = ColorMapProject.open_project(path)
    again.set_output_color(0, (1, 2, 3))
    again.save_project(path)                                  # reads its texture from the same file
    with zipfile.ZipFile(path) as z:
        assert len(z.read("texture/crate.png")) > 0
    assert ColorMapProject.open_project(path).output_rgb(0) == (1, 2, 3)
    assert not list(tmp_path.glob("*.tmp"))


def test_texture_file_notices_changes(texture):
    t = TextureFile.at(texture)
    assert t.read() == texture.read_bytes()
    texture.write_bytes(b"other")
    assert t.read() is None
    texture.unlink()
    assert t.read() is None


@pytest.mark.parametrize("make, says", [
    (lambda p: p.write_text("not a zip"), "isn't a Color Mapper project"),
    (lambda p: zipfile.ZipFile(p, "w").close(), "isn't a Color Mapper project"),
    (lambda p: _zip(p, {"project.json": "[]"}), "isn't a Color Mapper project"),
    (lambda p: _zip(p, {"project.json": json.dumps({"format": FORMAT + 1, "channels": []})}),
     "newer version"),
    (lambda p: _zip(p, {"project.json": json.dumps({"format": 1, "channels": []})}), "no texture"),
    (lambda p: _zip(p, {"project.json": json.dumps({"format": 1, "channels": []}),
                        "texture/x.png": "not an image"}), "can't be read"),
])
def test_bad_files(tmp_path, make, says):
    path = tmp_path / "bad.cmap"
    make(path)
    with pytest.raises(ProjectError, match=says):
        ColorMapProject.open_project(path)


def _zip(path, members: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w") as z:
        for name, text in members.items():
            z.writestr(name, text)


def test_newer_format_changes_nothing(texture, tmp_path):
    p = edited(texture)
    data = p.project_dict()
    data["format"] = FORMAT + 1
    before = p.snapshot()
    with pytest.raises(ProjectError, match="newer version"):
        p.apply_project(data)
    assert np.array_equal(p.labels, before.labels) and p.output_colors == before.output_colors


@pytest.mark.parametrize("version", ["0.2", "0.3", "0.4"])
def test_old_projects_apply(texture, tmp_path, version):
    p = edited(texture)
    old = p.project_dict()
    del old["format"], old["texture"]
    old["source"] = str(texture)
    old["groups"] = old.pop("channels")
    s = old["settings"]
    s["k"] = s.pop("channel_count")
    s["ignore_alpha"] = False
    if version == "0.2":
        del s["alpha_mode"]
        for g in old["groups"]:
            del g["output_hex"], g["alpha_edits"], g["output_alpha"], g["position"]
    path = tmp_path / "old.cmproj.json"
    path.write_text(json.dumps(old))
    q = ColorMapProject.from_file(texture)
    q.apply_project(path)
    assert np.array_equal(q.labels, p.labels) and q.settings.k == 5
    if version != "0.2":
        same(q, p)
    with pytest.raises(ProjectError, match="before 1.0"):
        ColorMapProject.open_project(path)


def test_read_project_reads_both(texture, tmp_path):
    p = edited(texture)
    p.save_project(tmp_path / "a.cmap")
    (tmp_path / "b.cmproj.json").write_text(json.dumps({"groups": []}))
    assert read_project(tmp_path / "a.cmap")["channels"]
    assert read_project(tmp_path / "b.cmproj.json") == {"groups": []}


def test_colors_json_has_the_format(texture):
    rep = edited(texture).colors_report()
    assert rep["format"] == FORMAT and rep["settings"]["channel_count"] == 5
    assert "detail_kept" in edited(texture).fidelity_report()


# ------------------------------------------------------------ editor -------

def test_open_a_cmap_in_the_editor(win, qtbot, texture, tmp_path):
    p = edited(texture)
    path = tmp_path / "p.cmap"
    p.save_project(path)
    win.open_image(path)
    qtbot.waitUntil(lambda: win.project is not p and win.project.output_rgb(1) == (9, 8, 7),
                    timeout=20_000)
    wait_idle(qtbot, win)
    assert win.project_path == path and not win.is_unsaved()
    win._merge([0, 1])
    assert win.save_project()                                 # Ctrl+S goes back into it
    assert ColorMapProject.open_project(path).num_groups == p.num_groups - 1


def test_old_project_opened_directly_says_how(win, tmp_path, monkeypatch):
    from color_mapper.ui import main_window
    said = []
    monkeypatch.setattr(main_window, "inform", lambda _w, _t, text: said.append(text))
    (tmp_path / "x.cmproj.json").write_text("{}")
    before = win.project
    win.open_image(tmp_path / "x.cmproj.json")
    assert "Use channels from a project" in said[0] and win.project is before


# ------------------------------------------------------- double-click ------

@pytest.mark.parametrize("args, editor", [
    ([], True), (["C:/a/crate.cmap"], True), (["C:/a/CRATE.CMAP"], True),
    (["crate.png"], False), (["a.cmap", "-o", "out"], False), (["--version"], False)])
def test_what_the_exe_opens(args, editor):
    assert entry.opens_editor(args) == editor


def test_double_click_opens_the_editor(monkeypatch):
    seen = []
    import color_mapper.ui.app as app
    monkeypatch.setattr(app, "main", lambda image=None: seen.append(image) or 0)
    monkeypatch.setattr(sys, "argv", ["ColorMapper.exe", "C:/a/crate.cmap"])
    assert entry.main() == 0 and seen == ["C:/a/crate.cmap"]


# --------------------------------------------------------- file types ------

TEST_KEY = r"Software\ColorMapperTest"


@pytest.fixture
def registry(monkeypatch):
    """A key of our own instead of the real Software\\Classes."""
    if sys.platform != "win32":
        pytest.skip("Windows only")
    monkeypatch.setattr(file_types, "CLASSES", TEST_KEY)
    file_types._delete_tree(TEST_KEY)
    yield
    file_types._delete_tree(TEST_KEY)


def test_register_move_and_remove(registry, tmp_path):
    exe = tmp_path / "ColorMapper.exe"
    assert not file_types.is_registered(exe)
    file_types.sync(exe, True)
    assert file_types.is_registered(exe)
    assert file_types._get(rf"{TEST_KEY}\.cmap") == "ColorMapper.Project"
    assert file_types._get(rf"{TEST_KEY}\ColorMapper.Project\DefaultIcon") == f'"{exe}",0'
    assert file_types._get(rf"{TEST_KEY}\ColorMapper.Project\shell\open\command") == f'"{exe}" "%1"'
    moved = tmp_path / "elsewhere" / "ColorMapper.exe"
    file_types.sync(moved, True)                                  # the next start fixes it
    assert file_types.is_registered(moved) and not file_types.is_registered(exe)
    file_types.sync(moved, False)
    assert file_types._get(rf"{TEST_KEY}\.cmap") is None
    assert file_types._get(rf"{TEST_KEY}\ColorMapper.Project") is None


def test_another_programs_cmap_stays(registry, tmp_path):
    file_types._set(rf"{TEST_KEY}\.cmap", "Other.Program")
    file_types._set(rf"{TEST_KEY}\ColorMapper.Project", "left over")
    file_types.sync(tmp_path / "ColorMapper.exe", False)
    assert file_types._get(rf"{TEST_KEY}\.cmap") == "Other.Program"
    assert file_types._get(rf"{TEST_KEY}\ColorMapper.Project") is None


def test_from_source_nothing_happens(registry):
    file_types.sync(None, True)
    assert file_types._get(rf"{TEST_KEY}\.cmap") is None


@pytest.mark.parametrize("answer, on", [("Yes", True), ("Not now", False)])
def test_asked_once(win, registry, tmp_path, monkeypatch, answer, on):
    from color_mapper.ui import main_window
    exe = tmp_path / "ColorMapper.exe"
    asked = []
    monkeypatch.setattr(updater, "running_exe", lambda: exe)
    monkeypatch.setattr(main_window, "choose", lambda *a: asked.append(a) or answer)
    win.check_file_type()
    assert win.prefs.file_type == ("on" if on else "off")
    assert file_types.is_registered(exe) == on
    win.check_file_type()
    assert len(asked) == 1


def test_closed_question_asks_again(win, registry, tmp_path, monkeypatch):
    from color_mapper.ui import main_window
    exe = tmp_path / "ColorMapper.exe"
    asked = []
    monkeypatch.setattr(updater, "running_exe", lambda: exe)
    monkeypatch.setattr(main_window, "choose", lambda *a: asked.append(a) or "")
    win.check_file_type()
    assert win.prefs.file_type == "" and not file_types.is_registered(exe)
    win.check_file_type()
    assert len(asked) == 2


def test_not_asked_from_source(win, monkeypatch):
    from color_mapper.ui import main_window
    monkeypatch.setattr(updater, "running_exe", lambda: None)
    monkeypatch.setattr(main_window, "choose", lambda *a: pytest.fail("asked"))
    win.check_file_type()
    assert win.prefs.file_type == ""


def test_preferences_switch(win, registry, tmp_path, monkeypatch):
    from color_mapper.ui.preferences import PreferencesDialog
    exe = tmp_path / "ColorMapper.exe"
    monkeypatch.setattr(updater, "running_exe", lambda: exe)
    d = PreferencesDialog(win.prefs, win.apply_preferences, win)
    assert d.file_box.isEnabled() and not d.file_box.isChecked()
    d.file_box.setChecked(True)
    assert not file_types.is_registered(exe)                     # only on OK
    d.accept()
    assert win.prefs.file_type == "on" and file_types.is_registered(exe)
    d = PreferencesDialog(win.prefs, win.apply_preferences, win)
    d.file_box.setChecked(False)
    d.reject()
    assert file_types.is_registered(exe)                         # Cancel changes nothing
    d = PreferencesDialog(win.prefs, win.apply_preferences, win)
    d.file_box.setChecked(False)
    d.accept()
    assert win.prefs.file_type == "off" and not file_types.is_registered(exe)
