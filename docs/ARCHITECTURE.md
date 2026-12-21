# Architecture

Where things are in the code, how they work together, and where to add something. For the algorithms behind it, read [How it works](HOW_IT_WORKS.md).

## The big picture

```
        texture file
             |
             v
   core.ColorMapProject  <---- edits ----  ui/  (the editor)
   pixels, colors, channels                 cli.py  (the command line)
             |
             v
   mask, reconstruction, .txt, .json, .cmap project
```

- **`ColorMapProject`** in `core.py` is the heart. It holds one texture and its channels, and does all the work: sorting, editing, rendering, exporting. It knows nothing about windows.
- **The editor and the command line** only call its methods. Anything the editor can do to a project can also be done from a script or a test.

**Words:** the app and the files say *channel*, the code says *group*. They're the same thing. A *slot* is one of the 8 mask colors: R, G, B, C, M, Y, W, K.

## Modules

`src/color_mapper/`

| File | Job |
|---|---|
| `core.py` | the project: analysis, sorting, edits, export, `.cmap` project files |
| `palette.py` | the 8 slots, and the math for sRGB, linear and Lab colors |
| `cli.py` | the command line |
| `updater.py` | finds, verifies and installs new versions |
| `__main__.py` | start of the exe: no arguments opens the editor, otherwise the command line |
| `__init__.py` | the version number and app name |

`src/color_mapper/ui/`

| File | Job |
|---|---|
| `app.py` | starts Qt, loads the fonts and the icon, opens the window |
| `main_window.py` | the main window. **Every edit goes through here** |
| `channel_panel.py` | the list of channels on the left |
| `viewport.py` | the views and their layout, zooming, panning, the box tool, and placing the tools on the views |
| `toolbar.py` | the toolbar, the tools of each view, the tabs and dragging them |
| `selection.py` | what's selected, the click rules, and the bar at the bottom of the views |
| `render.py` | draws the view images and the dimming, in the background |
| `color_list.py` | the window with all colors |
| `color_tools.py` | color picker, Color Shift and the Alpha panel |
| `dropper.py` | the color dropper of the picker: a see-through window over the Original view |
| `dialogs.py` | the frame of all our windows, messages, and Export |
| `preferences.py` | the saved preferences and their window |
| `file_types.py` | tells Windows to open `.cmap` files with the exe (registry, your user only) |
| `errors.py` | writes unexpected errors to `error.log` and shows a message |
| `update_dialog.py` | the download progress window |
| `titlebar.py` | the custom title bar, snapping and resizing |
| `widgets.py` | shared parts: pills, sliders, swatches, menus |
| `theme.py` | all colors and sizes, and the stylesheet made from them |
| `workers.py` | runs slow work in the background |

## The project's data

| Attribute | Content |
|---|---|
| `rgba` | the original pixels. **Never changed** |
| `colors` | the list of different colors in the image |
| `inverse` | for every pixel, the number of its color in `colors` |
| `counts` | for every color, how many pixels use it |
| `labels` | for every color, the number of its group |
| `group_slot` | for every group, its mask color |
| `output_colors` | for every group, the color the user picked, or `None` |
| `output_alpha` | for every group, how solid its color is (255 = fully) |
| `alpha_edits` | for every group, how its transparency is changed (`AlphaEdit`) |
| `order` | the groups in the order the editor shows them. Nothing that's exported depends on it |
| `settings` | alpha mode and cutoff, detail, export type and so on |

An edit only changes the last seven. That makes edits fast, and an undo step (`Snapshot`) small.

## What happens when you edit

Example: merging two channels.

1. The channel panel sends the signal `mergeRequested`. It doesn't change anything itself.
2. The main window calls `_change(...)` with the edit. That saves a snapshot for undo, runs `project.merge_groups(...)` and fixes the selection.
3. `refresh()` updates the panel and asks for new view images.
4. `render.py` draws them in the background, and the window shows them when they're done.

Two rules keep this simple:

- **The project is the only copy of the data.** Windows read from it and never keep their own version.
- **Every change goes through `MainWindow._change`.** That's what makes undo, the unsaved-changes question and the redraw work.

**Live previews** (Color Shift, the picker, the Alpha panel) don't change the project. They pass temporary colors or alpha edits to `render_input`. Only Apply or OK makes an edit, so Cancel has nothing to undo.

## Background work

Slow work would freeze the window, so it runs on other threads. The main window has four `JobRunner`s:

| Runner | Does | Can you edit meanwhile? |
|---|---|---|
| `jobs` | open, sort, export, and edits on big images | no, the controls are disabled |
| `renders` | draws the views | yes |
| `overlays` | draws the dimming around the selection | yes |
| `stats` | measures "detail kept" and the color error | yes |

- **Widgets may only be touched on the main thread.** Do the work in the job, and update widgets in its `on_done` function.
- The last three work on copies. If something changed meanwhile, they run again.

## Where to add things

**A new edit**
1. Add a method to `ColorMapProject`, and tests for it in `test_editing.py`.
2. In `main_window.py`, call it through `_change(...)`, from a button, menu or signal.

**A new setting that's saved with the project**
1. Add a field *with a default* to `Settings` in `core.py`, and check its range in `validate()`. If you replace an old field, convert it in `Settings.from_dict`.
2. Saving is automatic, and older files get the default. If it needs a command line option, add it in `cli.py`.
3. Describe it in [FILE_FORMATS.md](FILE_FORMATS.md).

**A new preference** (belongs to the user, not to the project): add it to `preferences.py` and apply it in `MainWindow.apply_preferences`.

**A new export type:** add it to `IMAGE_FORMATS` and `save_image` in `core.py`. It has to be lossless. The command line offers it by itself.

**A new export file:** write it in `export()` in `core.py`, and add it to `EXPORT_FILES` in `dialogs.py`.

**A new window:** subclass `AppDialog` from `dialogs.py`. It brings the title bar, rounded corners and theme.

**A new color or size:** add it to `theme.py`, for both themes. Don't write colors into other files.

**A new tool:** create it in `toolbar.py`, with a tooltip. If it matters for all views, put it in one of the groups of `ToolBar`. If it belongs to one view, put it in `ViewTools` and list it under that view in `by_view`. Connect it in `MainWindow._build_toolbar`, and decide in `_sync_actions` when it's available and what its tooltip says when it isn't.

**A new use for the alpha:** add a mode to `ALPHA_MODES` in `core.py`. `mask_alpha_table` and `view_alpha_table` decide what it does to the mask and the views. Describe it in `ALPHA_TIPS` in `toolbar.py`.

**A new view:** add it to `TABS` in `main_window.py` and draw it in `render.py`. The grid in `viewport.places` has room for four.

**A tool that works on the selected channels or on all:** show a `ChannelBadges` row (`color_tools.py`) and use `MainWindow._targets()`, like Color Shift and Alpha edits do.

**A menu that lists channels:** use `add_channel` from `channel_panel.py`, in the order of `project.order`, so the entries have their colored badges.

**A color code on screen:** use `theme.code()`, which follows the user's preference.

## Tests

| File | Covers |
|---|---|
| `test_palette.py` | color math |
| `test_core.py`, `test_detail.py` | sorting, the basic edits, export |
| `test_editing.py` | moving and finding colors, shades, channel colors, alpha, export choices |
| `test_alpha_per_channel.py` | alpha edits for each channel, in the engine and in the panel |
| `test_alpha_and_order.py` | alpha modes, opacity, the order of channels, names of exported files |
| `test_image_io.py` | image types and big images |
| `test_cli_updater.py` | the command line and updating, without the internet |
| `test_ui_shell.py`, `test_ui_editor.py` | the window, views and channel panel |
| `test_ui_selection.py` | clicking, Shift, the tools, the color window |
| `test_ui_round3.py` | round handles, hover scrollbars, size shortcuts, highlighting |
| `test_ui_round3b.py` | toolbars, tooltips, all colors, dragging channels, transparency, color codes, export names |
| `test_ui_round4.py` | status bar, layout of the views, dragging tabs, tools on the views |
| `test_ui_round5.py` | rounded tooltips, letters on the badges, the channel count in the sidebar |
| `test_ui_dropper.py` | the color dropper |
| `test_ui_tools.py` | picker, Color Shift, alpha, export, project files |
| `test_cmap.py` | `.cmap` files, older project layouts, opening by double-click, the file type |
| `test_release_1_0.py` | the new name, release files, the icon, the error log, the color window's scrollbar |

Tests use images generated in code. **Never add real game textures to the repository.**
