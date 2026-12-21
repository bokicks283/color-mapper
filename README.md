# <img src="src/color_mapper/ui/icons/app.png" width="40" align="top" alt=""> Color Mapper

Turn any texture into an **8-color RGBCMYWK material-ID mask**, and get the **color of every channel as a hex code**.

Import the mask into your engine and paste the hex codes into your material's color parameters. The asset looks like the original texture again, but now every region can be recolored with a single parameter.

![The editor: channels on the left; original, mask and reconstruction on the right](docs/images/editor_dark.png)

It's built for Unreal Engine "color map" materials that blend 8 colors from a mask's R, G and B channels, and works for any other 8-ID mask workflow.

## What it does

- **Sorts colors into up to 8 channels** automatically, and keeps visible detail such as grain and borders.
- **Lets you adjust everything:** merge, split and move colors; select by pixel, box or similar color; undo and redo.
- **Changes the look before you export:** pick channel colors, shift hue or tint, edit alpha, all with live preview.
- **Handles any resolution and most image types.** Exports lossless PNG, TGA, BMP or TIFF.
- **Works in batches** from the command line.

## Quick start

1. Download `ColorMapper.exe` from the [latest release](https://github.com/bokicks283/color-mapper/releases/latest). There's nothing to install.
2. Double-click it. If Windows warns about an unknown app, click **More info**, then **Run anyway** ([why](docs/TROUBLESHOOTING.md#windows-protected-your-pc)).
3. Open a texture (**Ctrl+O**), adjust the channels if you like, then export (**Ctrl+E**). **Ctrl+S** saves it all as a `.cmap` project to open again later.
4. Import the `_mask` file into Unreal and paste the hex codes, as the [Unreal guide](docs/UNREAL_GUIDE.md) shows.

Prefer the terminal? `ColorMapper.exe texture.png -o out` does it in one line.

The [changelog](CHANGELOG.md) lists what's new in each version. From 1.0 on, projects, exported files and the command line stay compatible within 1.x. Before 1.0, the app was called ColorMask Mapper.

## Guides

**Using it**
- [User guide](docs/USER_GUIDE.md): every feature of the editor, and all shortcuts
- [Command line](docs/CLI.md): options, batch examples, exit codes
- [Unreal guide](docs/UNREAL_GUIDE.md): texture settings, the material, pasting the colors
- [File formats](docs/FILE_FORMATS.md): what's in each exported file
- [Troubleshooting](docs/TROUBLESHOOTING.md)

**Working on it**
- [Build guide](docs/BUILD.md): set up, run from source, test, build the exe
- [Publishing guide](docs/PUBLISHING.md): how to release a new version
- [Architecture](docs/ARCHITECTURE.md): the modules, and where to add things
- [How it works](docs/HOW_IT_WORKS.md): the ideas and algorithms, step by step

## License

MIT, see [LICENSE](LICENSE). The bundled fonts, Roboto and Reem Kufi, are under the SIL Open Font License (texts in [src/color_mapper/ui/fonts/](src/color_mapper/ui/fonts/)). The editor uses Qt for Python (PySide6), which is LGPL-licensed; the exe bundles it unmodified.
