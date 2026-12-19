# File formats

For a texture called `crate.png`:

| File | Content |
|---|---|
| `crate_mask.png` | the color map (or `.tga`, `.bmp`, `.tif`) |
| `crate_reconstruction.png` | the mask with the channels' colors |
| `crate_colors.txt` | the colors, to read and paste |
| `crate_colors.json` | the colors with all details, for scripts |
| `crate.cmproj.json` | the project: your edits, to load again |

Hex codes are `RRGGBB`, with a `#` in front only in the `.txt` file.

## Images

Both images have the size of the original, and its alpha with your alpha edits. The mask contains only the 8 exact mask colors.

| Type | Transparency | Notes |
|---|---|---|
| PNG | yes | |
| TIFF | yes | LZW compression (lossless) |
| TGA | yes | 24-bit if the image is fully opaque, otherwise 32-bit. Uncompressed unless `--tga-rle` is used |
| BMP | no | exporting a mask with transparent pixels as BMP gives an error |

## `_colors.txt`

```
ColorMask Mapper 0.3.0  -  source: crate.png  (512x512)
Mask: crate_mask.png
Paste each hex into the matching material-instance parameter (color picker > Hex sRGB).
Fidelity: detail kept 66.5%, contrast 79.1%, color error dE 2.61 (95% under 10.19)

RedColor      #B64131   coverage  26.12%   linear (0.4678, 0.0529, 0.0307)
              original colors: #BE4834, #B03A2E, #9B3B2A, #902F25
BlueColor     (unused)
```

It lists at most 16 original colors per channel. A color you changed has `(edited, original #...)` on its line.

## `_colors.json`

| Field | Content |
|---|---|
| `tool`, `version` | `colormask-mapper`, and the version that wrote the file |
| `source` | file name of the texture |
| `size` | `[width, height]` |
| `mask_file` | file name of the mask |
| `settings` | see [Settings](#settings) |
| `fidelity` | how close the result is to the original |
| `slots` | 8 entries, one per mask color |

**`fidelity`**

| Field | Content |
|---|---|
| `mean_delta_e` | average color error per pixel (Lab delta E) |
| `p95_delta_e` | 95% of the pixels have an error below this |
| `edges_kept` | share of differing neighbor pixels that still differ, 0 to 1 |
| `contrast_kept` | contrast between neighbor pixels, relative to the original (1 = same) |

**Each entry of `slots`**

| Field | Content |
|---|---|
| `slot` | `R`, `G`, `B`, `C`, `M`, `Y`, `W` or `K` |
| `name`, `parameter` | for example `Red` and `RedColor` |
| `mask_color` | its color in the mask, for example `FF0000` |
| `used` | `false` if no channel has this mask color. The fields below are then missing |
| `hex`, `srgb` | the channel's color, as hex and as `[r, g, b]` from 0 to 255 |
| `linear` | the same color as linear floats, for Unreal's `LinearColor` |
| `original_hex` | the average of the original colors |
| `edited` | `true` if the channel's color was changed |
| `pixels`, `coverage_percent` | how much of the image it covers, not counting transparent pixels |
| `original_colors` | every original color in the channel, as `{"hex", "pixels"}` |

## `.cmproj.json` (project)

```json
{
 "tool": "colormask-mapper",
 "version": "0.3.0",
 "source": "C:\\Textures\\crate.png",
 "settings": { "k": 6, "alpha_threshold": 8, "seed": 0 },
 "groups": [
  {
   "slot": "R",
   "output_hex": null,
   "original_hex": "B64131",
   "colors": ["BE4834", "B03A2E", "9B3B2A", "902F25"]
  }
 ]
}
```

(`settings` is shortened here.)

- `groups` has one entry per channel, 1 to 8. "Group" is the older word for channel.
- `colors` lists the channel's original colors. This is what decides which color belongs where.
- `output_hex` is the color you picked for the channel, or `null` if you didn't change it.
- `original_hex` is only there for people and scripts to read. Loading ignores it.
- `source` is the texture's path as it was opened, so **it can contain folder names from your PC**. Loading ignores it.

Projects from older versions still load. Settings they don't have get their default.

## Settings

| Field | Values | Meaning |
|---|---|---|
| `k` | 1 to 8 | channels to create with Auto Assign |
| `detail_balance` | 0 or more | detail (low) or color accuracy (high) |
| `seed` | whole number | makes Auto Assign repeatable |
| `alpha_threshold` | 0 to 255 | the alpha cutoff |
| `ignore_alpha` | true / false | treat every pixel as solid |
| `alpha_strength` | 0 to 200 | percent, 100 = unchanged |
| `alpha_contrast` | -100 to 100 | 0 = unchanged |
| `alpha_invert` | true / false | swap transparent and solid |
| `image_format` | `png`, `tga`, `bmp`, `tiff` | export type |
