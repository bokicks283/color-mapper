# Command line

Run the exe with arguments and it works without opening the editor:

```
ColorMaskMapper.exe crate.png -o out
```

That sorts the colors, writes the files to `out`, and prints a summary of the channels: mask color, hex code, coverage, number of original colors, and how faithful the result is.

If you installed the Python package instead (see the [build guide](BUILD.md)), the command is `colormask-mapper`.

## Examples

| Command | Does |
|---|---|
| `ColorMaskMapper.exe crate.png` | writes the files next to the image |
| `ColorMaskMapper.exe crate.png -o out -k 6` | 6 channels, into the folder `out` |
| `ColorMaskMapper.exe textures -o out` | every image in a folder |
| `ColorMaskMapper.exe textures --mapping crate.cmproj.json` | the same channels for every image |
| `ColorMaskMapper.exe sign.png --alpha-threshold 128` | alpha below 128 counts as transparent |
| `ColorMaskMapper.exe sign.png --ignore-alpha` | a fully opaque mask |
| `ColorMaskMapper.exe rock.png --alpha-data` | the alpha isn't transparency: copy it to the mask unchanged |
| `ColorMaskMapper.exe planks.png --detail-balance 0.5` | keeps more detail |
| `ColorMaskMapper.exe crate.png --format tga --reconstruction` | TGA, plus a picture of the final look |

## Options

| Option | Meaning | Default |
|---|---|---|
| `inputs` | image files and/or folders. Subfolders aren't searched | |
| `--batch FOLDER` | same as giving the folder as an input | |
| `-o`, `--out FOLDER` | where to write | next to each image |
| `-k`, `--channels K` | how many channels to create, 1 to 8 | 8 |
| `--mapping FILE` | use the channels of a saved project instead of sorting | |
| `--alpha-threshold N` | pixels with alpha below N (0 to 255) count as transparent | 8 |
| `--ignore-alpha` | treat every pixel as solid, and write a fully opaque mask | off |
| `--alpha-data` | the alpha stores something else (roughness, height...): every pixel counts, and the mask gets the alpha unchanged | off |
| `--detail-balance L` | 0 or more. Lower keeps detail, higher keeps colors accurate | 1.0 |
| `--seed N` | random seed. The same seed gives the same result | 0 |
| `--format TYPE` | `png`, `tga`, `bmp` or `tiff` | png |
| `--tga-rle` | compress TGA files (still lossless) | off |
| `--reconstruction` | also write a picture of the final look | off |
| `--no-project` | don't write the `.cmproj.json` file | off |
| `--check-update` | check for a newer version and exit | |
| `--version`, `--help` | print and exit | |

Use only one of the three alpha options at a time.

`--groups` is an older name for `--channels` and still works.

Input files can be PNG, TGA, JPG, BMP, TIFF or WEBP.

## What it writes

For `crate.png`: `crate_mask.png`, `crate_colors.txt`, `crate_colors.json` and `crate.cmproj.json`, plus `crate_reconstruction.png` with `--reconstruction`. [File formats](FILE_FORMATS.md) describes them. **Existing files with these names are overwritten.**

In a folder, files named `..._mask` or `..._reconstruction` are skipped, so you can run it on the same folder again.

## Same channels for many textures

1. Set up one texture in the editor and save the project (**Ctrl+S**).
2. Run the others with `--mapping that_project.cmproj.json`.

Every image then uses the same channels, including any channel colors and opacity you changed. Colors the project doesn't know go to the channel with the closest color. The alpha settings come from the command line, not from the project.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | everything worked |
| 1 | at least one image failed (the others were still written), or the update check failed |
| 2 | wrong options, a missing file, or no images found |

## Waiting for it to finish

The exe is a windowed program, so PowerShell and cmd don't wait for it, and its output can appear after the prompt has come back. In a PowerShell script, use one of these:

```powershell
# waits and shows the output
.\ColorMaskMapper.exe crate.png -o out | Out-Host

# waits and gives the exit code
$p = Start-Process .\ColorMaskMapper.exe -ArgumentList "crate.png -o out" -Wait -PassThru
$p.ExitCode
```

`colormask-mapper` from the Python package is a normal console program and doesn't need this.
