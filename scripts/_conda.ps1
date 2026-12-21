<#
    Shared helpers for the other scripts. "Dot-source" it to use them:

        . "$PSScriptRoot\_conda.ps1"

    (The leading dot runs this file *in the caller's scope*, so the functions
    defined here become available to the calling script.)
#>

$EnvName = "color-mapper"

function Find-Conda {
    <#
        Return the full path to conda.exe, or $null if it can't be found.
        Miniconda often isn't on PATH (the installer recommends against it),
        so we also check the default install locations.
    #>
    $onPath = Get-Command conda.exe -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }

    $roots = @(
        "$env:USERPROFILE\miniconda3",
        "$env:LOCALAPPDATA\miniconda3",
        "$env:ProgramData\miniconda3",
        "$env:USERPROFILE\anaconda3",
        "$env:LOCALAPPDATA\anaconda3",
        "$env:ProgramData\anaconda3"
    )
    foreach ($root in $roots) {
        $exe = Join-Path $root "Scripts\conda.exe"
        if (Test-Path $exe) { return $exe }
    }
    return $null
}

function Get-EnvPython {
    <#
        Return the python.exe of the "color-mapper" env, or $null if the env
        doesn't exist. We call that python directly (instead of `conda run`),
        which is faster and handles arguments with spaces/newlines reliably.
    #>
    param([string]$Conda)
    $envs = (& $Conda env list --json | ConvertFrom-Json).envs
    $dir  = $envs | Where-Object { (Split-Path -Leaf $_) -eq $EnvName } | Select-Object -First 1
    if (-not $dir) { return $null }
    return (Join-Path $dir "python.exe")
}

function Require-EnvPython {
    <# Like Get-EnvPython, but exits with a helpful message if anything is missing. #>
    $conda = Find-Conda
    if (-not $conda) {
        Write-Host "conda not found. Run scripts\setup_dev.ps1 first." -ForegroundColor Red
        exit 1
    }
    $py = Get-EnvPython -Conda $conda
    if (-not $py) {
        Write-Host "The '$EnvName' env doesn't exist. Run scripts\setup_dev.ps1 first." -ForegroundColor Red
        exit 1
    }
    Enable-EnvPath -Python $py
    return $py
}

function Enable-EnvPath {
    <#
        Do the important part of `conda activate` for this script's process:
        put the env's folders at the front of PATH.

        Why it matters: conda installs the C libraries that numpy/Pillow
        depend on (libjpeg, zlib, openblas...) as DLLs in <env>\Library\bin.
        Windows only finds DLLs via PATH, so without this, PyInstaller can't
        find them to bundle them, and the built exe crashes with
        "DLL load failed".
    #>
    param([string]$Python)
    $envDir = Split-Path -Parent $Python
    $env:PATH = "$envDir;$envDir\Library\mingw-w64\bin;$envDir\Library\usr\bin;" +
                "$envDir\Library\bin;$envDir\Scripts;$env:PATH"
}
