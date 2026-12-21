# File formats

For a texture called `crate.png`:

| File | Content |
|---|---|
| `crate_mask.png` | the color map (or `.tga`, `.bmp`, `.tif`) |
| `crate_reconstruction.png` | the mask with the channels' colors |
| `crate_colors.txt` | the colors, to read and paste |
| `crate_colors.json` | the colors with all details, for scripts |
| `crate.cmap` | the project: the texture and your edits, to open again |

These are the default names. The editor lets you choose others; the command line always uses these.

Hex codes are `RRGGBB`, with a `#` in front only in the `.txt` file. The color code setting in the preferences doesn't change the files.

## Images

Both images have the size of the original. The mask contains only the 8 exact mask colors. Their alpha depends on the [alpha mode](USER_GUIDE.md#alpha):

| Mode | Mask | Reconstruction |
|---|---|---|
| Transparency | the texture's alpha with your alpha edits. Also multiplied by the channels' opacity if you turn that on in Export | the same, always with the channels' opacity |
| Data | the texture's alpha, unchanged | solid, apart from the channels' opacity |
| Ignore | solid | solid, apart from the channels' opacity |

| Type | Alpha | Notes |
|---|---|---|
| PNG | yes | |
| TIFF | yes | LZW compression (lossless) |
| TGA | yes | 24-bit if the image is fully opaque, otherwise 32-bit. Uncompressed unless `--tga-rle` is used |
| BMP | no | exporting an image that isn't fully solid as BMP gives an error |

## `_colors.txt`

```
Color Mapper 0.3.0  -  source: crate.png  (512x512)
Mask: crate_mask.png
Paste each hex into the matching material-instance parameter (color picker > Hex sRGB).
Fidelity: detail kept 66.5%, contrast 79.1%, color error dE 2.61 (95% under 10.19)

RedColor      #B64131   coverage  26.12%   linear (0.4678, 0.0529, 0.0307)
              original colors: #BE4834, #B03A2E, #9B3B2A, #902F25
BlueColor     (unused)
```

It lists at most 16 original colors per channel. A color you changed has `(edited, original #...)` on its line. A channel that isn't solid has 8 digits, `#RRGGBBAA`, and its alpha after the linear values.

## `_colors.json`

| Field | Content |
|---|---|
| `format` | the layout of the file, see [Compatibility](#compatibility) |
| `tool`, `version` | `color-mapper`, and the version that wrote the file |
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
| `detail_kept` | share of differing neighbor pixels that still differ, 0 to 1 |
| `contrast_kept` | contrast between neighbor pixels, relative to the original (1 = same) |

**Each entry of `slots`**

| Field | Content |
|---|---|
| `slot` | `R`, `G`, `B`, `C`, `M`, `Y`, `W` or `K` |
| `name`, `parameter` | for example `Red` and `RedColor` |
| `mask_color` | its color in the mask, for example `FF0000` |
| `used` | `false` if no channel has this mask color. The fields below are then missing |
| `hex`, `srgb` | the channel's color, as hex and as `[r, g, b]` from 0 to 255 |
| `alpha` | the channel's opacity, 0 to 255 (255 = solid) |
| `alpha_edits` | how the channel's transparency was changed, see [below](#alpha-edits) |
| `linear` | the same color as linear floats, for Unreal's `LinearColor` |
| `original_hex` | the average of the original colors |
| `edited` | `true` if the channel's color was changed |
| `pixels`, `coverage_percent` | how much of the image it covers, not counting transparent pixels |
| `original_colors` | every original color in the channel, as `{"hex", "pixels"}` |

## `.cmap` (project)

A `.cmap` file is a ZIP file, like a `.docx`. You can open a copy with any ZIP program to look inside. It holds two things:

| Part | Content |
|---|---|
| `project.json` | the channels, their colors and the settings |
| `texture/crate.png` | the texture you opened, byte for byte, so nothing is lost: 16-bit, alpha, everything |

Only the texture's file name is stored, not its folder, so sending a `.cmap` to someone doesn't show your folder names. If the texture file changed on disk after you opened it, the project stores the pixels the app has as a PNG instead.

**`project.json`**

```json
{
 "format": 1,
 "tool": "color-mapper",
 "version": "1.0.0",
 "texture": "crate.png",
 "settings": { "channel_count": 6, "alpha_threshold": 8, "seed": 0 },
 "channels": [
  {
   "slot": "R",
   "output_hex": null,
   "original_hex": "B64131",
   "output_alpha": 255,
   "alpha_edits": { "strength": 100, "contrast": 0, "invert": false },
   "position": 0,
   "colors": ["BE4834", "B03A2E", "9B3B2A", "902F25"]
  }
 ]
}
```

(`settings` is shortened here.)

- `channels` has one entry per channel, 1 to 8.
- `colors` lists the channel's original colors. This is what decides which color belongs where.
- `output_hex` is the color you picked for the channel, or `null` if you didn't change it.
- `output_alpha` is the channel's opacity, 0 to 255.
- `alpha_edits` is how the channel's transparency is changed, see [below](#alpha-edits).
- `position` is where the editor shows the channel in its list, starting at 0.
- `original_hex` is only there for people and scripts to read. Opening ignores it.
- `texture` is the name of the texture file inside the project.

## Settings

| Field | Values | Meaning |
|---|---|---|
| `channel_count` | 1 to 8 | channels to create with Auto Assign |
| `detail_balance` | 0 or more | detail (low) or color accuracy (high) |
| `seed` | whole number | makes Auto Assign repeatable |
| `alpha_threshold` | 0 to 255 | the alpha cutoff |
| `alpha_mode` | `transparency`, `data`, `ignore` | what the alpha means |
| `image_format` | `png`, `tga`, `bmp`, `tiff` | export type |

## Alpha edits

Each channel has its own:

| Field | Values | Meaning |
|---|---|---|
| `strength` | 0 to 200 | percent, 100 = unchanged |
| `contrast` | -100 to 100 | 0 = unchanged |
| `invert` | true / false | swap transparent and solid |

They only work if `alpha_mode` is `transparency`. Test builds before 0.3.0 had one set for the whole image, in `settings`, as `alpha_strength`, `alpha_contrast` and `alpha_invert`. Loading gives those values to every channel.

## Compatibility

From 1.0.0 on, every 1.x version opens projects and reads exported files of every earlier 1.x version, and writes the same fields. Fields may be added; removing or renaming one waits for 2.0.

`format` says which layout a file has. It's `1` now and only goes up when the layout changes. A project with a higher `format` than the app knows isn't opened: the app asks you to update instead of guessing.

**Files from before 1.0** still work:

| Before 1.0 | 1.0 | |
|---|---|---|
| `crate.cmproj.json`, without the texture | `crate.cmap` | open the texture, then **File > Use channels from a project**. The command line takes it with `--mapping` |
| `"groups"` | `"channels"` | "group" was the old word for channel |
| `settings.k` | `settings.channel_count` | |
| `settings.ignore_alpha` | `settings.alpha_mode` | read only if `alpha_mode` is missing |
| `fidelity.edges_kept` | `fidelity.detail_kept` | only in `_colors.json`, nothing reads it back |

The old names are read but no longer written. Settings that older projects don't have get their default: solid channels, in the order they were saved. Version 0.4 and older can't open a `.cmap`.
