# User guide

![The editor](images/editor_dark.png)

On the left are the **channels**: up to 8, one for each mask color. On the right are the **views** of your texture. The bar at the bottom shows what's open, how faithful the result is, and details about what you click.

**Contents**
- [The basic steps](#the-basic-steps)
- [Views](#views)
- [Auto Assign](#auto-assign)
- [Channels](#channels)
- [Selecting](#selecting)
- [Channels with many colors](#channels-with-many-colors)
- [Changing colors](#changing-colors)
- [Alpha](#alpha)
- [Exporting](#exporting)
- [Saving your work](#saving-your-work)
- [Preferences and updates](#preferences-and-updates)
- [Shortcuts](#shortcuts)

## The basic steps

1. **Import** a texture with the first toolbar button or **Ctrl+O**. Its colors are sorted into channels right away.
2. **Compare** the views, and adjust the channels where you want something else.
3. **Export** with **Ctrl+E**, then follow the [Unreal guide](UNREAL_GUIDE.md).
4. **Save the project** with **Ctrl+S** if you may want to change it later.

## Views

The tabs at the top right turn each view on or off. With several on, they share the space, and zoom and pan together.

| View | Shows |
|---|---|
| **Original** | your texture, with any alpha edits |
| **Color Map** | the mask you'll import, with only the 8 mask colors |
| **Reconstruction** | the final look: the mask with each channel's color |

- **Zoom:** mouse wheel
- **Pan:** drag with the middle button, or Shift+drag with the left one
- **Fit the image to the view:** the last toolbar button, or **F**

## Auto Assign

Importing a texture runs Auto Assign once. It sorts all colors into channels and, where it can, keeps colors that sit next to each other (grain, borders, scratches) apart. The controls on the **Color Map** view sort them again:

- **Channels:** how many to create, 1 to 8.
- **Detail:** lower keeps more detail, higher keeps each channel's color closer to the original colors. 1.0 balances both.
- **Auto Assign:** sorts again with the current settings.

Each of these replaces your own channel edits and channel colors. **Ctrl+Z** brings them back.

The bar at the bottom shows how good the result is, always compared with the original colors:

| Number | Meaning |
|---|---|
| detail kept | how many of the differences between neighboring pixels survive |
| contrast | how strong those differences are, compared to the original |
| color error dE | how far colors are off on average. Below about 1 you can't see it |

## Channels

Each row is one channel. The card shows its mask color, how much of the image it covers, and its original colors as round swatches. The **hex card** on the right is the color the channel gets in your material.

| To... | Do this |
|---|---|
| change the mask color | click the letter badge. If another channel has that color, the two swap |
| combine two channels | click **Merge Channel** and pick the one to merge into. That channel keeps its color |
| divide a channel | click **Split Channel**. This needs a free channel, so merge two first if all 8 are used |
| see an original color bigger | hover its swatch |
| highlight a color's pixels | click its swatch |
| move a color to another channel | right-click its swatch |
| copy the hex code | Shift+click the hex card |

To give the channels more room, drag the gap between them and the views.

## Selecting

Whatever you select stays bright, and everything else is dimmed in all views.

![One channel and one color selected](images/selection.png)

| Click | Selects |
|---|---|
| a channel's card | the channel |
| a pixel in **Color Map** or **Reconstruction** | its channel |
| a pixel in **Original** | exactly that color |
| a swatch | that color |

**Shift+click** adds to the selection, or removes what's already in it. You can mix channels and colors.

**To deselect,** click the same thing again, click beside the image, or press **Esc**.

Two toolbar tools select many colors at once:

- **Select similar:** click a pixel to select every color close to it. The slider that appears sets how close; moving it updates your last click.
- **Box select:** drag a rectangle to select every color inside it. While this tool is on, pan with the middle mouse button.

With both, hold Shift to add to the selection. To turn a tool off, click its button again, or press **Esc** when nothing is selected.

A bar at the bottom of the views acts on the selection:

- **Move to...** puts the selected colors into a channel.
- **New channel** gives them a channel of their own.
- **Merge channels** combines the selected channels into the one you selected first.
- **Clear** deselects.

## Channels with many colors

Noisy or scanned textures can have thousands of colors per channel. The card then shows up to 24 **shades**, each standing for a bundle of similar colors. Hover a shade to see how many. Clicking or right-clicking it works on the whole bundle. Shades are only a way to display the colors and don't change the mask.

**See all** opens the full list:

![The See all window](images/see_all.png)

Sort by use, lightness or hue, or type part of a hex code to find a color. Clicking works as everywhere else, and what you select is highlighted in the views. The window can stay open while you work.

## Changing colors

Every channel starts with the average of its original colors. If you change that color, the new one is used in the Reconstruction view, the copied hex codes and the exported files. An asterisk after the hex code marks a changed color.

**One channel:** click its hex card. Pick a color or type a hex code, and watch the Reconstruction view. Cancel puts the old color back.

![The color picker](images/color_picker.png)

**One or more channels:** click **Color Shift** on the Reconstruction view.

![Color Shift on two channels](images/color_shift.png)

- The letter badges show which channels change. Click them, or select channels in the main window. With nothing selected, all channels change.
- **Tint** mixes in the color of the round swatch. Click the swatch to pick another color.
- **Hue**, **Saturation** and **Brightness** change the existing colors.
- **Apply** keeps the result, **Cancel** drops it. Nothing is dimmed while this window is open, so you see the real colors.

**Back to the original color:** right-click a hex card. **Reset colors** on the Reconstruction view does it for the selected channels, or for all if none is selected.

## Alpha

Both controls are on the Original view.

![The Alpha panel](images/alpha_panel.png)

- **Ignore Alpha** treats the whole image as solid. The exported mask is then fully opaque.
- **Alpha** opens a small panel:
  - **Strength** makes the image more transparent (below 100%) or more solid (above).
  - **Contrast** pushes values towards fully solid or fully transparent. Below 0 it evens them out.
  - **Invert** swaps transparent and solid.
  - **Cutoff:** pixels with less alpha than this don't count when colors are sorted and coverage is measured. Their alpha is still exported.
  - **Reset** undoes all of it.

The edited alpha shows in every view and is exported with the mask. Your texture file is never changed.

## Exporting

![The Export window](images/export.png)

Choose a folder and tick what you need. Your choices are remembered.

| File | Use |
|---|---|
| **Color map** | the mask to import |
| **Reconstruction** | a picture of the final look |
| **Color list (.txt)** | the hex code for each material parameter |
| **Color data (.json)** | everything about the channels, for scripts |

The image types are PNG, TGA, BMP and TIFF, all lossless. JPG isn't offered because it blurs the edges between channels into wrong mask colors. BMP can't store transparency.

**Copy all hex codes** puts the whole list on the clipboard, if you don't need a file.

[File formats](FILE_FORMATS.md) describes each file in detail.

## Saving your work

**Save project** (**Ctrl+S**) stores your channels, colors and alpha settings in a small `.cmproj.json` file. It doesn't contain the texture.

To continue later, import the same texture and choose **File > Load project**. You can also load the project onto a *different* version of the texture: colors the project doesn't know go to the channel with the closest color.

Exporting doesn't save the project. If you have unsaved changes, the app asks before you close it, import another image or update.

## Preferences and updates

**File > Preferences** (**Ctrl+,**) has the theme, text size, UI size and the default export type. Changes show right away, and Cancel puts them back. This is the light theme:

![The editor in the light theme](images/editor_light.png)

The app looks for a new version when it starts and highlights **Update** if there is one. Click it to download and install the update; the app then restarts. Nothing is installed without asking.

## Shortcuts

| Key | Action |
|---|---|
| Ctrl+O | Import image |
| Ctrl+S | Save project |
| Ctrl+Shift+S | Save project as |
| Ctrl+E | Export |
| Ctrl+Z / Ctrl+Y | Undo / redo |
| Esc | Deselect; press again to turn the tool off |
| F | Fit the image to the view |
| Ctrl+, | Preferences |
| F1 | Short help |

| Mouse | Action |
|---|---|
| Wheel | Zoom |
| Middle-drag, Shift+drag | Pan |
| Click / Shift+click | Select / add to the selection |
| Right-click a swatch | Move the color |
| Click / Shift+click / right-click a hex card | Change / copy / reset the color |
