<#
.SYNOPSIS
    Build dist\ColorMaskMapper.exe: one file, no Python needed to run it.

.DESCRIPTION
    PyInstaller analyses which modules our code imports, collects them plus a
    copy of the Python interpreter, and packs everything into one .exe. When
    the exe starts, it unpacks itself to a temp folder and runs from there
    (that's why the first launch takes a second or two).

    Only runtime code is bundled: pytest, PyInstaller and the tests/ folder
    are never imported by the app, and we exclude them explicitly anyway.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
#>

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
        "--console",              # console app: CLI output works in terminals;
                                  # __main__.py hides the window on double-click
        "--name", "ColorMaskMapper",
        "--paths", "src",         # where to find the colormask_mapper package
        # Dev-only packages must never end up in the shipped exe:
        "--exclude-module", "pytest",
        "--exclude-module", "_pytest",
        "--exclude-module", "PyInstaller",
        "--specpath", "build",    # keep the generated .spec file out of the repo root
        "scripts\exe_entry.py"
    )
    & $py @pyiArgs            # "splatting": passes the array as separate arguments
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

    $exe = Join-Path $RepoRoot "dist\ColorMaskMapper.exe"
    $sizeMb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host ""
    Write-Host "Built $exe ($sizeMb MB)" -ForegroundColor Green
    & $exe --version
}
finally {
    Pop-Location
}
