# Unreal guide

You need two things from ColorMask Mapper:

- **the mask:** `name_mask.png` (or `.tga` / `.tif`)
- **the hex codes:** click **Copy all hex codes** in the Export window, or tick **Color list (.txt)**

## 1. Import the mask

Drag the file into the Content Browser, open the texture and set:

| Setting | Value | Why |
|---|---|---|
| **sRGB** | off | the mask is data, not a picture |
| **Compression Settings** | `Masks (no sRGB)` or `UserInterface2D (RGBA)` | the default compression can shift colors where two channels meet |
| **Filter** | `Nearest` for crisp edges | the default filter blends the edges slightly, which is usually fine at normal viewing distance |

In the material, the texture sampler's **Sampler Type** has to match the compression, for example *Masks*.

## 2. The material

The material needs one color parameter per mask color, and has to pick the right one for each pixel. If your project already has a "color map" material function that takes 8 colors, use that and go to step 3.

Otherwise, seven **Lerp** nodes do it:

```
 Alpha = mask B           Alpha = mask G     Alpha = mask R

 Lerp(Black,  Blue)    --+
                         +-- Lerp --+
 Lerp(Green,  Cyan)    --+          |
                                    +-- Lerp --> Base Color
 Lerp(Red,    Magenta) --+          |
                         +-- Lerp --+
 Lerp(Yellow, White)   --+
```

In each Lerp, the first or upper input goes into **A** and the second or lower one into **B**. Make the 8 colors **Vector Parameters** with these names, so they match the exported list:

| Mask color | R G B | Parameter |
|---|---|---|
| Red | 1 0 0 | `RedColor` |
| Green | 0 1 0 | `GreenColor` |
| Blue | 0 0 1 | `BlueColor` |
| Cyan | 0 1 1 | `CyanColor` |
| Magenta | 1 0 1 | `MagentaColor` |
| Yellow | 1 1 0 | `YellowColor` |
| White | 1 1 1 | `WhiteColor` |
| Black | 0 0 0 | `BlackColor` |

## 3. Paste the colors

1. Create a **material instance** and set its mask texture.
2. For each color parameter, open the color picker and paste the code into the **Hex sRGB** field, *not* Hex Linear.
3. Skip channels marked *unused*. They don't appear in the mask, so their color doesn't matter.

The asset should now look like the Reconstruction view. To recolor a region, change its parameter. Several instances can share one mask.

## Transparency

The mask's alpha channel holds the texture's alpha, including your alpha edits. Connect it to **Opacity** or **Opacity Mask** if the asset needs it. With **Ignore Alpha** on, the mask is fully opaque.

## Why the mask has hard edges

The material blends cleanly only between two mask colors that differ in *one* of R, G and B, such as Red and Yellow. Halfway between Red and Green it would mix in Yellow and Black too. That's why the mask contains only the 8 exact colors, and why compression and filtering matter.

If something looks wrong, see [Troubleshooting](TROUBLESHOOTING.md#the-colors-are-wrong-in-unreal).
