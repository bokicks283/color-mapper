# Changelog

Version numbers are MAJOR.MINOR.PATCH: the last number goes up for fixes, the middle one for new features.

## 0.3.0 (not released yet)

### New
- **New editor**, rebuilt with Qt: dark and light theme, rounded windows and menus, its own title bar, and adjustable text and UI size.
- **Split views:** show the original, the color map and the reconstruction side by side. They zoom and pan together.
- **Select and highlight:** click a swatch or a pixel to highlight exactly that color. Select similar colors, or everything in a box. Shift+click adds to the selection.
- **Channels with many colors** show grouped shades, and a "See all" window to sort, search and select them.
- **Channel colors:** pick a channel's output color, or use Color Shift to change tint, hue, saturation and brightness of one or more channels.
- **Alpha editing:** strength, contrast, invert and cutoff.
- **Redo**, and undo now covers every kind of edit.
- **Save project** is separate from Export, and the app asks before unsaved changes are lost.
- **Export** lets you choose which files to write, and can copy all hex codes.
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
