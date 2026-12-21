# Build guide

How to run the app from source, test it and build the exe. You need Windows to build the exe. If you only want to *use* the app, [download it](https://github.com/bokicks283/color-mapper/releases/latest) instead.

## 1. Get the code

You need [Git](https://git-scm.com/downloads).

```powershell
git clone https://github.com/bokicks283/color-mapper.git
cd color-mapper
```

## 2. Set up Python

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_dev.ps1
conda activate color-mapper
```

The script creates a separate Python environment called `color-mapper` with everything the project needs. It uses Miniconda, and offers to install it if you don't have it. Run it again whenever `environment.yml` or `pyproject.toml` changes.

If `conda` isn't recognized, use the **Anaconda Prompt** from the Start menu for `conda activate`.

Before 1.0 the environment was called `colormask`. If you still have it, remove it with `conda env remove -n colormask`.

**Without conda,** you can run and test the app with any Python 3.10 or newer. The build script needs the conda environment.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

`-e` means *editable*: Python runs the code straight from `src/`, so your changes work without installing again.

## 3. Run it

```powershell
color-mapper-gui                # the editor
color-mapper crate.png -o out   # the command line
```

## 4. Test it

```powershell
pytest      # all tests; no windows open
pyright     # type check, the same one VS Code shows
```

Both should finish without errors before you commit. GitHub runs both again on every pull request (the **tests** check); wait for it to be green before merging. One test file is enough while you work, for example `pytest tests/test_core.py`.

## 5. Build the exe

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

The result is `dist\ColorMapper.exe`: one file with Python, Qt and the fonts inside. The script prints its size, and its version as proof that it starts. **Close any copy running from `dist` first,** because Windows locks it.

You don't need to activate the environment for this. `-DistPath other_folder` builds somewhere else.

Try the new exe before you share it: open a texture, export it, and run it once from a terminal.

## Where things are

| Path | Content |
|---|---|
| `src/color_mapper/` | the app, see [Architecture](ARCHITECTURE.md) |
| `tests/` | the tests. They only use images generated in code |
| `scripts/` | setup, build and release |
| `docs/` | these guides |
| `pyproject.toml` | the project's name, libraries and tool settings |
| `environment.yml` | the conda environment |
| `build/`, `dist/` | created by the build, not part of the repository |

Libraries the app needs go into `dependencies` in `pyproject.toml`. Tools only developers need go into its `dev` list, so they don't end up in the exe.

## Common problems

| Problem | Fix |
|---|---|
| "running scripts is disabled on this system" | start the script with `powershell -ExecutionPolicy Bypass -File ...`, as above |
| "conda not found" | run `scripts\setup_dev.ps1` first |
| `PermissionError` or "Access is denied" for `dist\ColorMapper.exe` | a copy is still running. Close it and build again |
| the exe says "DLL load failed" | it was built by calling PyInstaller directly. Use `build_exe.ps1`, which makes conda's DLLs findable |
| the exe is hundreds of MB bigger than expected | numpy came with Intel MKL. Run `setup_dev.ps1` again, which uses the smaller OpenBLAS |
| a file you added is missing in the exe | PyInstaller only finds Python code. Add other files with `--add-data` in `build_exe.ps1`, and under `package-data` in `pyproject.toml` |

Next: [publish a new version](PUBLISHING.md).
