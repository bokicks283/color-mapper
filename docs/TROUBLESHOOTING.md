# Troubleshooting

**Contents**
- [Windows protected your PC](#windows-protected-your-pc)
- [It starts slowly](#it-starts-slowly)
- [Updating](#updating)
- [The exe can't be replaced or deleted](#the-exe-cant-be-replaced-or-deleted)
- [The colors are wrong in Unreal](#the-colors-are-wrong-in-unreal)
- [The result loses detail](#the-result-loses-detail)
- [All 8 channels are in use](#all-8-channels-are-in-use)
- [BMP can't store transparency](#bmp-cant-store-transparency)
- [Very big images](#very-big-images)
- [The terminal shows nothing, or the prompt comes back too early](#the-terminal-shows-nothing-or-the-prompt-comes-back-too-early)
- [Double-clicking a .cmap doesn't open the app](#double-clicking-a-cmap-doesnt-open-the-app)
- [Reset the preferences](#reset-the-preferences)
- [Something went wrong](#something-went-wrong)
- [Something else](#something-else)

## Windows protected your PC

Windows SmartScreen shows this for programs that aren't signed with a paid certificate, and this one isn't. Click **More info**, then **Run anyway**.

To make sure your copy is the published one, run this and compare the result with the `.sha256` file on the [release page](https://github.com/bokicks283/color-mapper/releases/latest) (available from version 0.3.0 on):

```powershell
Get-FileHash ColorMapper.exe
```

## It starts slowly

The exe unpacks itself to a temporary folder every time it starts, which can take a few seconds. The first start may take longer because the virus scanner checks it.

## Updating

| Message or problem | What to do |
|---|---|
| "The folder ... is read-only" | The app can only replace itself in a folder it may write to. Move the exe, for example to `Documents`, or download the new version yourself |
| "This release has no checksum to verify the download with" | The app only installs downloads it can verify. Download the new version yourself |
| "The download is damaged" | Nothing was changed. Try again later, or download it yourself |
| "The files couldn't be replaced" | The old version was put back. Close other copies of the app and try again |
| A `ColorMapper.old.exe` is next to the app | That's the previous version. The app deletes it on the next start, and you can delete it too |
| A copy called `ColorMaskMapper.exe` | That's the name before 1.0. It updates like any other and keeps its file name; you can rename it to `ColorMapper.exe` |
| Version 0.2.0 only opens the download page | Updating from inside the app came with 0.3.0. Replace the exe yourself this once |

## The exe can't be replaced or deleted

It's still running. Close all its windows. If that doesn't help, end **ColorMapper.exe** in the Task Manager; unsaved changes are lost.

## The colors are wrong in Unreal

| What you see | Check |
|---|---|
| everything too bright or too dark | the codes go into **Hex sRGB**, not Hex Linear |
| colored fringes between regions | **Compression** is `Masks` or `UserInterface2D`, and **Filter** is `Nearest` |
| two regions swapped | the parameter names and the order of the Lerp inputs, see the [Unreal guide](UNREAL_GUIDE.md#2-the-material) |
| a sampler type error | **Sampler Type** in the material matches the texture's compression |
| still wrong | **sRGB** is off in the mask's texture settings |

## The result loses detail

- Use all 8 channels.
- Move **Detail** on the Color Map view to the left and let go.
- Merge two channels that look alike, then split the one that lost its detail.

Eight colors can't show everything, so photos and noisy scans always look flatter than the original.

## All 8 channels are in use

A new channel needs a free mask color. Merge two channels first, then split or create one.

## BMP can't store transparency

Use PNG, TGA or TIFF. If you don't need the transparency, set the alpha mode in the toolbar to **Ignore**.

## Very big images

Any size opens as long as there's enough memory. Expect about 2 GB for an 8192 x 8192 texture, and more for larger ones. If a view says the image is too large for the graphics driver, you can still edit and export it.

## The terminal shows nothing, or the prompt comes back too early

That's normal for a windowed program. See [Waiting for it to finish](CLI.md#waiting-for-it-to-finish).

## Double-clicking a .cmap doesn't open the app

- Turn on **Open .cmap files with this app** in **Preferences**. It's only available in the exe, not when running from source.
- If another program took over `.cmap`, right-click the file, choose **Open with > Choose another app**, pick ColorMapper.exe and tick **Always**.
- A `.cmproj.json` from before 1.0 doesn't contain its texture. Open the texture, then use **File > Use channels from a project**.

## Reset the preferences

Close the app and run this in PowerShell. It deletes only the app's own preferences:

```powershell
Remove-Item HKCU:\Software\ColorMapper -Recurse
```

## Something went wrong

If the app runs into an error it didn't expect, it shows a message and writes the details to `error.log` in `%LOCALAPPDATA%\ColorMapper`. **Open log folder** in the message takes you there. Your work is still open: save the project under a new name to be safe.

## Something else

[Open an issue](https://github.com/bokicks283/color-mapper/issues) with the version (**Help > About**), what you did and what happened. Attach `error.log` if there is one. Don't attach textures you aren't allowed to share.
