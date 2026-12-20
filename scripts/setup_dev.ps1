<#
.SYNOPSIS
    One-time developer setup: find (or install) Miniconda, then create/update
    the "colormask" conda environment from environment.yml.

.DESCRIPTION
    You only need this if you want to WORK ON the tool (edit code, run tests,
    build the .exe). Just USING the tool only needs ColorMaskMapper.exe.

    Steps:
      1. Locate conda.exe: first on PATH, then in the usual install folders.
      2. If conda is missing, offer to install Miniconda with winget
         (asks first; never installs silently).
      3. Create the env if it doesn't exist, otherwise update it.
      4. Install this project into the env in editable mode with dev extras.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\setup_dev.ps1
#>

# Stop on the first error instead of carrying on in a broken state.
$ErrorActionPreference = "Stop"

# $PSScriptRoot is the folder this script lives in (scripts/). The repo root is
# its parent. We work from there so relative paths in environment.yml resolve.
$RepoRoot = Split-Path -Parent $PSScriptRoot
. "$PSScriptRoot\_conda.ps1"     # Find-Conda, Get-EnvPython, $EnvName

$conda = Find-Conda

if (-not $conda) {
    Write-Host "Miniconda/Anaconda was not found on this PC." -ForegroundColor Yellow

    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) {
        Write-Host "winget is not available, so it can't be installed automatically."
        Write-Host "Install Miniconda from https://www.anaconda.com/download/success (Miniconda section),"
        Write-Host "then run this script again."
        exit 1
    }

    # Always ask before installing software on someone's machine.
    $answer = Read-Host "Install Miniconda now with winget (per-user install)? [y/N]"
    if ($answer -notmatch '^(y|yes)$') {
        Write-Host "Cancelled. Install Miniconda yourself and re-run this script."
        exit 1
    }

    # --scope user: installs into the user profile, no admin rights required.
    winget install --id Anaconda.Miniconda3 --exact --scope user `
        --accept-package-agreements --accept-source-agreements
    $conda = Find-Conda
    if (-not $conda) {
        Write-Host "Miniconda was installed but conda.exe wasn't found. Open a new terminal and re-run." -ForegroundColor Red
        exit 1
    }
}

Write-Host "Using conda at: $conda" -ForegroundColor Cyan

Push-Location $RepoRoot
try {
    if (Get-EnvPython -Conda $conda) {
        Write-Host "Updating existing env '$EnvName'..." -ForegroundColor Cyan
        # --prune removes packages that were deleted from environment.yml.
        & $conda env update -n $EnvName -f environment.yml --prune
    } else {
        Write-Host "Creating env '$EnvName'..." -ForegroundColor Cyan
        & $conda env create -f environment.yml
    }
    if ($LASTEXITCODE -ne 0) { throw "conda failed with exit code $LASTEXITCODE" }

    # Make sure the editable install points at THIS checkout (harmless if
    # environment.yml already did it).
    $py = Get-EnvPython -Conda $conda
    & $py -m pip install -e ".[dev]"
    if ($LASTEXITCODE -ne 0) { throw "pip install failed with exit code $LASTEXITCODE" }
}
finally {
    Pop-Location
}

Write-Host ""
Write-Host "Done! Next steps:" -ForegroundColor Green
Write-Host "  conda activate $EnvName      (if conda isn't on PATH, use the 'Anaconda Prompt')"
Write-Host "  pytest                       run the tests"
Write-Host "  colormask-mapper-gui         launch the editor (Qt)"
Write-Host "  scripts\build_exe.ps1        build dist\ColorMaskMapper.exe"
