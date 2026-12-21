"""Tests for what changed for 1.0: the new name, ..."""

from PySide6.QtCore import QSettings

from color_mapper import APP_NAME, updater
from color_mapper.ui.preferences import take_over_old


def ini(tmp_path, name: str) -> QSettings:
    return QSettings(str(tmp_path / f"{name}.ini"), QSettings.Format.IniFormat)


# ------------------------------------------------------------- the name ------

def test_the_name():
    assert APP_NAME == "Color Mapper"
    assert updater.EXE_NAME == "ColorMapper.exe"
    assert updater.OLD_EXE_NAME == "ColorMaskMapper.exe"


def test_preferences_of_colormask_mapper_are_taken_over(tmp_path):
    old, new = ini(tmp_path, "old"), ini(tmp_path, "new")
    old.setValue("theme", "light")
    old.setValue("ui_percent", 120)
    assert take_over_old(new, old)
    assert new.value("theme") == "light" and int(str(new.value("ui_percent"))) == 120
    assert old.value("theme") == "light"                     # 0.x copies keep theirs
    old.setValue("theme", "dark")
    assert not take_over_old(new, old)                       # only once
    assert new.value("theme") == "light"


def test_nothing_to_take_over(tmp_path):
    new = ini(tmp_path, "new")
    assert not take_over_old(new, ini(tmp_path, "old")) and not new.allKeys()


def test_release_uploads_both_names():
    from pathlib import Path
    script = (Path(__file__).parents[1] / "scripts" / "release.ps1").read_text()
    assert "ColorMaskMapper.exe" in script and "$assets" in script
