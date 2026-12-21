# User guide

![The editor](images/editor_dark.png)

On the left are the **channels**: up to 8, one for each mask color. On the right are the **views** of your texture, with the **toolbar** and the tabs above them. The bar at the bottom shows what's open, how faithful the result is, and details about what you click.

**Contents**
- [The basic steps](#the-basic-steps)
- [The tools](#the-tools)
- [Views](#views)
- [Auto Assign](#auto-assign)
- [Channels](#channels)
- [Selecting](#selecting)
- [Channels with many colors](#channels-with-many-colors)
- [All colors](#all-colors)
- [Changing colors](#changing-colors)
- [Alpha](#alpha)
- [Exporting](#exporting)
- [Saving your work](#saving-your-work)
- [Preferences and updates](#preferences-and-updates)
- [Shortcuts](#shortcuts)

## The basic steps

1. **Open** a texture with the first button of the toolbar or **Ctrl+O**. Its colors are sorted into channels right away.
2. **Compare** the views, and adjust the channels where you want something else.
3. **Export** with **Ctrl+E**, then follow the [Unreal guide](UNREAL_GUIDE.md).
4. **Save the project** with **Ctrl+S** if you may want to change it later.

## The tools

Tools that matter for all views are in the toolbar beside the tabs. Tools that belong to one view are on that view, and show only while its tab is on.

| Where | Tools |
|---|---|
| Toolbar | Open, Export, Undo, Redo, [Select similar, Box select](#selecting), [All colors](#all-colors), [Fit, Split](#views), [what the alpha means](#alpha) |
| Above the channel list | [number of channels](#auto-assign) |
| **Color Map** view | [Detail, Auto Assign](#auto-assign) |
| **Reconstruction** view | [Color Shift, Reset colors](#changing-colors) |
| **Alpha** view | [Cutoff, Alpha edits](#cutoff-and-edits) |

**Auto Assign**, **Color Shift** and **Alpha edits** are also in the **Edit** menu. The last two turn on their view if it's off.

Hover any tool to see what it does and its shortcut. If a tool is grey, that also tells you why.

## Views

The tabs on top of the views turn each view on or off. With several on, they zoom and pan together.

| View | Shows |
|---|---|
| **Original** | your texture, with any alpha edits |
| **Color Map** | the mask you'll import, with only the 8 mask colors |
| **Reconstruction** | the final look: the mask with each channel's color |
| **Alpha** | the alpha that goes into the mask, in shades of grey |

- **Zoom:** mouse wheel
- **Pan:** drag with the middle button, or Shift+drag with the left one
- **Fit the image to the view:** the button with the four corners, or **F**. The image stays fitted until you zoom or pan

**Arranging the views**

| Views on | Layout |
|---|---|
| 2 | side by side or one above the other. The **Split** button switches between the two |
| 3 | the first one across the top, the other two below |
| 4 | one in each corner |

The order follows the tabs, from left to right. **Drag a tab** to move its view to another place. A line shows where it lands, and **Esc** cancels. The app remembers the order and the split.

## Auto Assign

Opening a texture runs Auto Assign once. It sorts all colors into channels and, where it can, keeps colors that sit next to each other (grain, borders, scratches) apart. These tools sort them again:

- **Channels** (above the channel list): how many to create, 1 to 8. After you merge or split, it still shows the number for Auto Assign. The bar at the bottom shows how many there are now.
- **Detail** (on the Color Map view): lower keeps more detail, higher keeps each channel's color closer to the original colors. 1.0 balances both.
- **Auto Assign** (beside it): sorts again with the current settings.

Each of these replaces your own channel edits and channel colors. **Ctrl+Z** brings them back.

The bar at the bottom shows how good the result is. Hover a number for an explanation.

| Number | Meaning |
|---|---|
| Detail kept | how many of the differences between neighboring pixels survive. Invisible ones count too, so a noisy texture can score low and still look good |
| Contrast | how much stronger or weaker those differences got. 0% is the same overall, minus looks flatter, plus looks harsher |
| Color error ΔE | how far colors are off on average. Below about 1 you can't see it |
| worst 5% | the worst 5% of the pixels are off by this much or more. If it's much higher than the average, some areas are clearly off |

**Why can contrast go up?** Two neighboring pixels that are nearly the same color can end up in two channels with very different colors. That makes their difference bigger than it was. Neighbors that end up in the same channel lose their difference, which makes contrast go down. Both happen in one image and can cancel out, so also look at Detail kept.

All of these compare your texture with the Reconstruction in the channels' original colors, so picking other colors doesn't change them.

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
| copy the color code | Shift+click the hex card |
| reorder the channels | drag a card or hex card up or down. A line shows where it lands, **Esc** cancels |

The order is only for you: it doesn't change the mask, the colors or the exported files. It's saved with the project. Auto Assign goes back to largest first.

To give the channels more room, drag the gap between them and the views.

## Selecting

Whatever you select stays as it is, and everything else fades in all views: to black, or to grey if you selected something dark.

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

A bar at the bottom of the views shows how many pixels are selected, with their share of all pixels that count, and acts on the selection:

- **Move to...** puts the selected colors into a channel.
- **New channel** gives them a channel of their own.
- **Merge channels** combines the selected channels into the one you selected first.
- **Clear** deselects.

## Channels with many colors

Noisy or scanned textures can have thousands of colors per channel. The card then shows up to 24 **shades**, each standing for a bundle of similar colors. Hover a shade to see how many. Clicking or right-clicking it works on the whole bundle. Shades are only a way to display the colors and don't change the mask.

**See all** opens the full list.

## All colors

**All colors** in the toolbar lists every color of the image. **See all** on a card opens the same window with only that channel's colors. The first dropdown switches between the two.

![The window with all colors](images/see_all.png)

Hover a color for its code, its share of the image and its channel. Sort by use, lightness or hue, or type part of a color code to find a color. Clicking works as everywhere else, and what you select is highlighted in the views. The window can stay open while you work.

## Changing colors

Every channel starts with the average of its original colors. If you change that color, the new one is used in the Reconstruction view, the copied color codes and the exported files. An asterisk after the code marks a changed channel.

**One channel:** click its hex card. Pick a color or type its code, and watch the Reconstruction view. Cancel puts the old color back.

![The color picker](images/color_picker.png)

**A color from your texture:** click the dropper beside the color code, then click a spot in the Original view. The color under the mouse shows next to it.

- The dropper turns the Original view on if it's off, and moves the color window aside if it's in the way.
- You can click as often as you like and watch the Reconstruction view. The mouse wheel zooms, middle-drag or Shift+drag pans.
- It takes the exact color of one pixel, not an average, and leaves the opacity as it is. Fully transparent pixels can't be picked.
- **Esc** or another click on the dropper puts it away. **OK** keeps the color.

**Opacity** makes a channel's color see-through. It becomes the last two digits of the color code, the way Unreal writes it (`B6413166` = 40%), and shows in the Reconstruction view on top of the texture's own alpha. How to use it in a material is in the [Unreal guide](UNREAL_GUIDE.md#transparency).

**One or more channels:** click **Color Shift** on the Reconstruction view, or in the **Edit** menu.

![Color Shift on two channels](images/color_shift.png)

- The letter badges show which channels change. Click them, or select channels in the main window. With nothing selected, all channels change.
- **Tint** mixes in the color of the round swatch. Click the swatch to pick another color.
- **Hue**, **Saturation** and **Brightness** change the existing colors.
- **Apply** keeps the result, **Cancel** drops it. If only some channels change, the rest stays dimmed, as with any selection.

**Back to the original, solid color:** right-click a hex card. **Reset colors** on the Reconstruction view does it for the selected channels, or for all if none is selected.

## Alpha

### What the alpha means

Not every texture uses its alpha for transparency. The **Alpha** dropdown in the toolbar says what yours means:

| Mode | Which pixels count | In the views | Alpha in the mask |
|---|---|---|---|
| **Transparency** (default) | those above the cutoff | see-through | the texture's, with your alpha edits |
| **Data** | all | solid | the texture's, exactly unchanged |
| **Ignore** | all | solid | fully solid |

Use **Data** if the alpha stores something else, such as roughness or height.

The **Alpha** tab shows the alpha that goes into the mask: black is 0, white is 255.

### Cutoff and edits

These two are on the Alpha view and only work in Transparency mode:

- **Cutoff:** pixels with less alpha than this are treated as empty. They don't count when colors are sorted into channels or coverage is measured, but they keep their alpha in the mask. 0 counts every pixel.
- **Alpha edits** opens a small panel:
  - The letter badges show **which channels change**. Click them, or select channels before you open the panel. With nothing selected, all channels change.
  - **Strength** makes them more transparent (below 100%) or more solid (above).
  - **Contrast** pushes values towards fully solid or fully transparent. Below 0 it evens them out.
  - **Invert** swaps transparent and solid.
  - **Reset** undoes all three, for the channels that are lit.
  - While the panel is open, only the Alpha view dims the other channels, so you see the real transparency in the other views.
  - `mixed` means the lit channels have different values. Moving that slider gives them all the same one; their other values stay as they are.

![The Alpha edits panel](images/alpha_panel.png)

Your texture file is never changed.

Each channel keeps its own alpha edits. When the channels themselves change:

| You... | The alpha edits |
|---|---|
| move a color to another channel | the color takes over that channel's edits |
| merge channels | the channel you merge into keeps its edits |
| split a channel | both halves keep them, so the picture stays the same |
| make a new channel from colors | it keeps them if those colors all had the same ones, else it starts without |
| use Auto Assign, Channels or Detail | they stay if all channels have the same ones. If not, they're reset, because the old channels are gone. **Ctrl+Z** brings them back |

### Transparent colors

A swatch that's half checkered belongs to a color that isn't solid. The left half is the color itself, the right half shows how see-through it is. One color can have a different alpha in different pixels, so the swatch shows the average. Hover it to see the range, for example *Alpha 40% (12 to 100%)*.

Transparent pixels show solid while they're selected, so you can see them. Only completely invisible pixels stay invisible.

## Exporting

![The Export window](images/export.png)

Choose a folder and tick what you need. Your choices are remembered.

| File | Use |
|---|---|
| **Color map** | the mask to import |
| **Reconstruction** | a picture of the final look |
| **Color list** (`.txt`) | the color code for each material parameter |
| **Color data** (`.json`) | everything about the channels, for scripts |

You can rename each file. Your names are kept while the same texture is open. The app never overwrites the texture you opened, and asks before it replaces a file whose name you changed. With the default names, exporting again simply replaces the old files.

The image types are PNG, TGA, BMP and TIFF, all lossless. JPG isn't offered because it blurs the edges between channels into wrong mask colors. BMP can't store alpha.

**Write channel opacity into the mask** multiplies the mask's alpha by each channel's opacity. It's off by default, and only available in Transparency mode when a channel isn't solid. Leave it off if your material already uses the A of the color parameters, or the opacity is applied twice.

**Copy all color codes** puts the whole list on the clipboard, if you don't need a file.

[File formats](FILE_FORMATS.md) describes each file in detail.

## Saving your work

**Save project** (**Ctrl+S**) stores the texture together with your channels, their order, colors and alpha settings in one `.cmap` file. The first save suggests the texture's name. **Save project as** (**Ctrl+Shift+S**) writes a copy under another name.

To continue later, open the `.cmap` with **Open** (**Ctrl+O**), or double-click it in Explorer. You can move or send it: it doesn't need the original texture.

**Use channels from a project** (File menu) applies a project's channels to the texture that's open, for example to a *different* version of it. Colors the project doesn't know go to the channel with the closest color. This also takes `.cmproj.json` projects from before version 1.0, which don't contain their texture.

Exporting doesn't save the project. If you have unsaved changes, the app asks before you close it, open another file or update.

### Opening projects with a double-click

On its first start, the app asks whether Windows should open `.cmap` files with it. If you say yes, Explorer shows them with the app's icon and opens them with a double-click. It's set for your Windows user only and needs no administrator rights.

Each start makes sure Windows uses the copy you started, so moving or updating the exe is fine. You can turn it on or off later in **Preferences**. Off removes the setting from Windows again.

## Preferences and updates

**File > Preferences** (**Ctrl+,**) has the theme, text size, UI size, the format of color codes, the default export type, and whether `.cmap` files open with the app. Changes show right away, and Cancel puts them back. This is the light theme:

![The editor in the light theme](images/editor_light.png)

**Color codes** sets how codes are shown and copied everywhere: `B64131`, `#B64131`, `B64131FF` or `#B64131FF`. The last two of 8 digits are the alpha, `FF` is solid. A color that isn't solid always shows them. Wherever you type a code, all four forms work.

The app looks for a new version when it starts and highlights **Update** if there is one. Click it to download and install the update; the app then restarts. Nothing is installed without asking.

## Shortcuts

| Key | Action |
|---|---|
| Ctrl+O | Open a texture or a project |
| Ctrl+S | Save project |
| Ctrl+Shift+S | Save project as |
| Ctrl+E | Export |
| Ctrl+Z / Ctrl+Y | Undo / redo |
| Esc | Deselect; press again to turn the tool off |
| F | Fit the image to the view |
| Ctrl and + / - | UI size |
| Ctrl+Shift and + / - | Text size |
| Ctrl+, | Preferences |
| F1 | Short help |

| Mouse | Action |
|---|---|
| Wheel | Zoom |
| Middle-drag, Shift+drag | Pan |
| Click / Shift+click | Select / add to the selection |
| Right-click a swatch | Move the color |
| Drag a channel | Reorder the list |
| Click / Shift+click / right-click a hex card | Change / copy / reset the color |
