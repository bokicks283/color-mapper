# ColorMask Mapper

Turn any texture into an **8-color RGBCMYWK material-ID mask**, and get the **color of every channel as a hex code**.

Import the mask into your engine, paste the hex codes into your material's color parameters, and the asset looks like the original texture again. Now, though, every region can be recolored with a single parameter.

| Original | Mask (what you import) | Reconstruction (mask + exported colors) |
|---|---|---|
| many colors, gradients | only R G B C M Y W K | approximates the original |

Built for Unreal Engine "color map" materials that blend 8 colors from a mask's R, G and B channels, but it works for any 8-ID mask workflow.

---

## For users: just run the exe

1. Download `ColorMaskMapper.exe` from the [latest release](https://github.com/bokicks283/colormask-mapper/releases/latest). Nothing else is needed: Python is bundled inside.
2. **Double-click** it to open the editor, or run it in a terminal with arguments for batch work (see [CLI](#command-line)).
3. The app checks for new versions on startup (Help → Check for updates) and opens the download page when one is out.

> Windows SmartScreen may warn about an unsigned exe the first time. Click **More info → Run anyway**.

### Using the editor

The window has the **channel panel** on the left (one row per channel, up to 8) and the **viewport** on the right.

1. **Import** an image (File → Import image, Ctrl+O, or the *Import* pill on the Original view). Its colors are sorted into up to 8 channels automatically, and each channel gets one mask color (R, G, B, C, M, Y, W or K).
   - Sorting is **detail-aware**: colors that sit next to each other in the image (wood grain, plank borders, scratches) are kept in separate channels even when they look similar, so the detail survives.
   - On the **Color Map** view: *Channels* sets how many channels **Auto Assign** makes, and the **Detail** slider (0–2) sets the trade-off. Lower keeps more detail, higher keeps each channel's color closer to its original colors. Channels are recomputed when you let go of the slider.
   - The status line at the bottom shows how faithful the result is: **detail kept** (share of neighboring-pixel differences that survive), **contrast**, and **color error** (ΔE; below ~1 is invisible).
2. **Adjust the channels** in the panel:
   - Click a channel's **letter badge** to change its mask color. If another channel has it, the two swap.
   - **Merge Channel** combines it with another channel. **Split Channel** breaks it in two.
   - The round **swatches** are the original colors in the channel. **Hover** one to see it enlarged with its hex and pixel share; **click** it to move that color to another channel or into a new one.
   - The **hex card** on the right is the color the channel gets in the material. **Shift+click** copies the hex.
   - Click a card, or click a pixel in any view, to select its channel. The other channels are dimmed in the views.
   - **Ctrl+Z** undoes.
3. **The views:** the tabs at the top right turn on **Original**, **Color Map** (the mask) and **Reconstruction** (the final look). Turn on several to compare them side by side; they zoom and pan together. Mouse wheel zooms, middle-drag or Shift+drag pans, **F** fits the image.
   - **Alpha cutoff** (Original view): pixels with alpha below this value are ignored when assigning, and keep their alpha in the output. **Ignore Alpha** treats every pixel as opaque, in the views and the export.
4. **Preferences** (File → Preferences, Ctrl+,): light or dark theme, text size, UI size, and the default export file type.
5. **Export (Ctrl+S)** asks for a folder and a file type, then writes:

   | File | What it is |
   |---|---|
   | `name_mask.png` | the 8-color mask to import (`.tga`, `.bmp` or `.tif` if you pick that type) |
   | `name_colors.txt` | hex code per material parameter, ready to paste, plus a fidelity line (detail kept, color error) |
   | `name_colors.json` | the same plus linear values, coverage, *every* original color per channel, and the fidelity numbers |
   | `name_reconstruction.png` | preview of the final look (same file type as the mask) |
   | `name.cmproj.json` | your channel edits: reload them later (File → Load project), or reuse them in batch with `--mapping` |

### Command line

```
ColorMaskMapper.exe texture.png                       # auto-assign, write outputs next to the image
ColorMaskMapper.exe texture.png -o out -k 6           # 6 channels, into ./out (-k = --channels)
ColorMaskMapper.exe textures\ --mapping crate.cmproj.json   # batch a folder with a saved mapping
ColorMaskMapper.exe sign.png --alpha-threshold 128    # treat alpha < 128 as transparent
ColorMaskMapper.exe sign.png --ignore-alpha           # opaque output, alpha ignored
ColorMaskMapper.exe planks.png --detail-balance 0.5   # favor detail (default 1.0; higher = color accuracy)
ColorMaskMapper.exe crate.png --format tga            # write crate_mask.tga (png, tga, bmp, tiff)
ColorMaskMapper.exe --check-update
ColorMaskMapper.exe --help                            # all options
```

If you installed with pip (below), the same commands are `colormask-mapper ...` and `colormask-mapper-gui`.

The exe is a windowed app, so when you run it from a terminal its output appears *after* the prompt comes back (press Enter for a fresh prompt). To wait for it to finish, for example in a script, pipe it: `ColorMaskMapper.exe crate.png | Out-Host`. `--groups` still works as an older name for `--channels`.

**Image sizes and types.** Any resolution works: 8k and 16k textures, and images over 180 megapixels that Pillow normally refuses. Inputs can be PNG, TGA, JPG, BMP, TIFF or WEBP, including 16-bit and grayscale files. Exports are always lossless (PNG, TGA, BMP or TIFF). JPG isn't offered because its compression blurs the hard edges between channels into colors that select the wrong material channel. BMP can't hold transparency, so for masks with transparent pixels use PNG, TGA or TIFF (or **Ignore alpha**). TGA is written uncompressed (`--tga-rle` compresses it, still lossless) and as 24-bit RGB when the mask is fully opaque.

---

## Using the mask in Unreal Engine

The material samples the mask and blends 8 colors with the *trilinear* formula: each output color is weighted by `r` or `1-r`, times `g` or `1-g`, times `b` or `1-b`. Pure corner colors select exactly one slot.

1. Import `name_mask.png` (or `.tga` / `.tif`). In the texture settings:
   - **sRGB: off**. The mask holds data, not colors, and corners stay exact either way, but off is the correct setting for masks.
   - **Compression: `Masks (no sRGB)`** or **`UserInterface2D (RGBA)`**. Avoid default DXT1/BC1, which can shift colors at region borders.
   - **Filter: `Nearest`** gives crisp borders. With Default/Bilinear, region edges blend slightly, which is usually fine at normal resolutions.
2. Assign the mask to the material instance's color map texture parameter.
3. Open `name_colors.txt` and paste each hex into its parameter (`RedColor`, `GreenColor`, `BlueColor`, `CyanColor`, `MagentaColor`, `YellowColor`, `WhiteColor`, `BlackColor`). Use the color picker's **Hex sRGB** field. Slots marked *unused* don't appear in the mask.

Why hard edges only? Because of the trilinear blend, a mask value halfway between two corners only blends those two slots cleanly when the corners differ in *one* channel (for example R and Y). Other pairs pull in extra slots. See [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

---

## For developers

The project uses **Miniconda** for its dev environment. You don't need anything installed beforehand: the setup script finds Miniconda, or offers to install it with `winget`.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_dev.ps1   # creates the "colormask" env
conda activate colormask
pytest                                                           # run the tests
pyright                                                          # type-check (same as VS Code's Pylance)
colormask-mapper-gui                                             # run the editor from source
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1   # -> dist\ColorMaskMapper.exe
```

Without conda, any Python 3.10+ works: `pip install -e ".[dev]"`.

Runtime and dev dependencies are kept separate:
- `pyproject.toml` `dependencies` lists runtime libraries only (numpy, Pillow, PySide6-Essentials for the Qt window). These are the only libraries that go into the exe.
- The `[dev]` extra (pytest, pytest-qt, PyInstaller) and the `tests/` folder never ship.

### Project layout

```
src/colormask_mapper/
  palette.py   the 8 slots + sRGB / linear / Lab color math
  core.py      image analysis, detail-aware channel assignment, edits, fidelity stats, export
  cli.py       command-line interface
  ui/          the Qt editor: app, main_window, channel_panel, viewport, widgets,
               titlebar, theme, preferences, workers, fonts/ (Roboto + Reem Kufi, OFL)
  updater.py   GitHub Releases update check
  __main__.py  exe entry: no args -> editor, args -> CLI
tests/         pytest suite (synthetic images only)
scripts/       setup_dev.ps1, build_exe.ps1, release.ps1
docs/HOW_IT_WORKS.md   a guided tour of the code and the ideas behind it
```

### Releasing an update

```powershell
powershell -ExecutionPolicy Bypass -File scripts\release.ps1 -Version 0.2.0
```

The script:
1. bumps the version,
2. runs the tests,
3. builds the exe,
4. commits and tags,
5. then asks before pushing and creating the GitHub release with the exe attached.

The question needs a person to answer it. If the script runs where nobody can answer (from a tool, a CI job, or with piped input), it stops before changing anything. Add `-Yes` to publish without the question when that's intended, for example when someone runs the release for you at your request.

Running copies of the app see the new release on their next start.

## License

MIT. See [LICENSE](LICENSE). The bundled fonts, Roboto and Reem Kufi, are under the SIL Open Font License (texts in `src/colormask_mapper/ui/fonts/`). The editor uses Qt for Python (PySide6), which is LGPL-licensed; the exe bundles it unmodified.
