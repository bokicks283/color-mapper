<#
.SYNOPSIS
    Build dist\ColorMapper.exe: one file, no Python needed to run it.

.DESCRIPTION
    PyInstaller analyses which modules our code imports, collects them plus a
    copy of the Python interpreter, and packs everything into one .exe. When
    the exe starts, it unpacks itself to a temp folder and runs from there
    (that's why the first launch takes a second or two).

    Only runtime code is bundled: pytest, PyInstaller and the tests/ folder
    are never imported by the app, and we exclude them explicitly anyway.

.PARAMETER DistPath
    Folder for the finished exe (default: dist). Handy for a test build
    while a copy from dist\ is still running and locked.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
#>

param([string]$DistPath = "dist")

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
. "$PSScriptRoot\_conda.ps1"
$py = Require-EnvPython

Push-Location $RepoRoot
try {
    $pyiArgs = @(   # (not "$args": that name is reserved by PowerShell)
        "-m", "PyInstaller",
        "--noconfirm",            # overwrite previous build output without asking
        "--clean",                # start from a clean cache (avoids stale builds)
        "--onefile",              # a single .exe instead of a folder of files
        "--windowed",             # a GUI program: no terminal window on double-click.
                                  # With arguments, __main__.py attaches to the
                                  # terminal that started it, so CLI output still shows.
        "--name", "ColorMapper",
        # The exe's own icon in Explorer and the taskbar (scripts\make_icon.py).
        "--icon", "$RepoRoot\src\color_mapper\ui\icons\app.ico",
        "--paths", "src",         # where to find the color_mapper package
        # The bundled fonts (Roboto, Reem Kufi + their licenses). Format:
        # "<source folder>;<folder inside the exe>".
        # (absolute path: with --specpath, relative paths would start in build\)
        "--add-data", "$RepoRoot\src\color_mapper\ui\fonts;color_mapper\ui\fonts",
        # The same icon for the windows (app.py loads it).
        "--add-data", "$RepoRoot\src\color_mapper\ui\icons;color_mapper\ui\icons",
        # Dev-only packages must never end up in the shipped exe:
        "--exclude-module", "pytest",
        "--exclude-module", "_pytest",
        "--exclude-module", "pytestqt",
        "--exclude-module", "PyInstaller",
        # The old tkinter editor is gone; leaving Tk out saves a few MB.
        "--exclude-module", "tkinter",
        "--specpath", "build",
        "--distpath", $DistPath,    # keep the generated .spec file out of the repo root
        "scripts\exe_entry.py"
    )
    & $py @pyiArgs            # "splatting": passes the array as separate arguments
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

    $exe = Join-Path (Resolve-Path $DistPath) "ColorMapper.exe"
    $sizeMb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host ""
    Write-Host "Built $exe ($sizeMb MB)" -ForegroundColor Green
    & $exe --version | Out-Host   # piped, so PowerShell waits for the GUI-type exe
}
finally {
    Pop-Location
}
