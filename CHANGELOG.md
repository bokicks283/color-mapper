# Changelog

Versions follow [Semantic Versioning](https://semver.org), MAJOR.MINOR.PATCH: the last number goes up for fixes, the middle one for new features. Until 1.0.0, the middle number also goes up for changes that break something, listed under **Breaking**.

## 0.4.0 (2026-12-20)

### New
- **Color dropper** in the color picker: click in the Original view to give a channel a color from your texture.

## 0.3.0 (2026-12-19)

### New
- **New editor**, rebuilt with Qt: dark and light theme, rounded windows and menus, its own title bar, and adjustable text and UI size.
- **Split views:** show the original, the color map, the reconstruction and the alpha at once, in a grid. They zoom and pan together. Drag the tabs to choose which view goes where.
- **Tools on the views:** each view has its own tools, and the ones for all views are beside the tabs.
- **Status bar** with the image's pixel count and an explanation of each result when you hover it.
- **Select and highlight:** click a swatch or a pixel to highlight exactly that color. Select similar colors, or everything in a box. Shift+click adds to the selection.
- **Channels with many colors** show grouped shades, and a window lists all colors of a channel or of the whole image, to sort, search and select them.
- **Reorder channels** by dragging them. This only changes the list, not the mask.
- **Channel colors:** pick a channel's output color, or use Color Shift to change tint, hue, saturation and brightness of one or more channels.
- **Opacity** for each channel's color. It goes into the color code, and into the mask if you want.
- **Color codes** with or without `#` and alpha digits, as you prefer.
- **Alpha editing:** strength, contrast and invert for one, several or all channels, and a cutoff.
- **Alpha modes:** say whether a texture's alpha is transparency, other data that must stay unchanged (`--alpha-data`), or should be ignored.
- **Redo**, and undo now covers every kind of edit.
- **Save project** is separate from Export, and the app asks before unsaved changes are lost.
- **Export** lets you choose which files to write and what to call them, and can copy all color codes. It never overwrites the imported texture.
- **TGA, BMP and TIFF** export (`--format`, `--tga-rle`).
- **Self-update:** the app can download, verify and install a new version itself.

### Changed
- Double-clicking the exe no longer opens a terminal window.
- The app says "channels" where it used to say "groups". `--groups` still works as an older name for `--channels`.
- **Ctrl+S** now saves the project. Export is **Ctrl+E**.
- The editor exports only the color map unless you tick more. The command line still writes the same files as before.

### Fixed
- Images of any size open, including those over 180 megapixels. Big images need far less memory.
- 16-bit grayscale and float images load with the right brightness.

To update from 0.2.0, download the new exe and replace the old one. Later versions can be installed from inside the app.

## 0.2.0 (2026-12-17)

- **Detail-aware sorting:** colors that sit next to each other, such as wood grain and borders, are kept in separate channels.
- Detail slider, and `--detail-balance` on the command line.
- Numbers that show how faithful the result is: detail kept, contrast and color error.

## 0.1.1 (2026-12-17)

- Fixes for type-checker errors and line endings in the source. The app behaves the same.

## 0.1.0 (2026-12-17)

- First release: automatic sorting into 8 channels, manual edits, export of the mask and the hex codes, command line, and a check for new versions.
