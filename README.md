# ColorMask Mapper

Turn any texture into an **8-color RGBCMYWK material-ID mask**, and get the **original color of every slot as a hex code**.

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

1. **Open image.** Colors are auto-grouped into up to 8 groups (the *Groups* spinner sets how many), and each group gets one mask color (slot).
   - Grouping is **detail-aware**: colors that sit next to each other in the image (wood grain, plank borders, scratches) are kept in separate groups even when they look similar, so the detail survives.
   - The **Detail ↔ Accuracy** slider sets the trade-off. Move it left to keep more detail, or right to keep each group's color closer to its original colors. Groups are recomputed when you let go of the slider.
   - The status bar shows how faithful the result is: **detail kept** (share of neighboring-pixel differences that survive), **contrast**, and **color error** (ΔE; below ~1 is invisible).
2. **Adjust:**
   - **Slot dropdown**: choose which mask color a group uses. If another group has it, the two swap.
   - **Merge into**: combine two groups. **Split**: break a group in two.
   - **Right-click** a color, in the original preview or in a group's swatch strip, to move it to another group or into a new one.
   - **Click** a preview to highlight the group under the cursor.
   - **Alpha threshold**: pixels with alpha below this value are ignored when grouping, and keep their alpha in the output. **Ignore alpha** treats every pixel as opaque.
   - **Ctrl+Z** undoes.
3. **Export (Ctrl+S)** writes:

   | File | What it is |
   |---|---|
   | `name_mask.png` | the 8-color mask to import (`.tga`, `.bmp` or `.tif` with `--format`) |
   | `name_colors.txt` | hex code per material parameter, ready to paste, plus a fidelity line (detail kept, color error) |
   | `name_colors.json` | the same plus linear values, coverage, *every* original color per slot, and the fidelity numbers |
   | `name_reconstruction.png` | preview of the final look (same file type as the mask) |
   | `name.cmproj.json` | your grouping edits: reload them later, or reuse them in batch with `--mapping` |

### Command line

```
ColorMaskMapper.exe texture.png                       # auto-group, write outputs next to the image
ColorMaskMapper.exe texture.png -o out -k 6           # 6 groups, into ./out
ColorMaskMapper.exe textures\ --mapping crate.cmproj.json   # batch a folder with a saved mapping
ColorMaskMapper.exe sign.png --alpha-threshold 128    # treat alpha < 128 as transparent
ColorMaskMapper.exe sign.png --ignore-alpha           # opaque output, alpha ignored
ColorMaskMapper.exe planks.png --detail-balance 0.5   # favor detail (default 1.0; higher = color accuracy)
ColorMaskMapper.exe crate.png --format tga            # write crate_mask.tga (png, tga, bmp, tiff)
ColorMaskMapper.exe --check-update
ColorMaskMapper.exe --help                            # all options
```

If you installed with pip (below), the same commands are `colormask-mapper ...` and `colormask-mapper-gui`.

**Image sizes and types.** Any resolution works: 8k and 16k textures, and images over 180 megapixels that Pillow normally refuses. Inputs can be PNG, TGA, JPG, BMP, TIFF or WEBP, including 16-bit and grayscale files. Exports are always lossless (PNG, TGA, BMP or TIFF). JPG isn't offered because its compression blurs the hard edges between slots into colors that select the wrong material slot. BMP can't hold transparency, so for masks with transparent pixels use PNG, TGA or TIFF (or **Ignore alpha**). TGA is written uncompressed (`--tga-rle` compresses it, still lossless) and as 24-bit RGB when the mask is fully opaque.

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
- `pyproject.toml` `dependencies` lists runtime libraries only (numpy, Pillow). These are the only libraries that go into the exe.
- The `[dev]` extra (pytest, PyInstaller) and the `tests/` folder never ship.

### Project layout

```
src/colormask_mapper/
  palette.py   the 8 slots + sRGB / linear / Lab color math
  core.py      image analysis, detail-aware grouping, slot assignment, edits, fidelity stats, export
  cli.py       command-line interface
  gui.py       tkinter editor
  updater.py   GitHub Releases update check
  __main__.py  exe entry: no args -> GUI, args -> CLI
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

MIT. See [LICENSE](LICENSE).
