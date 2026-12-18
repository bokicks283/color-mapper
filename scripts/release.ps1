<#
.SYNOPSIS
    Publish a new version: bump, test, build, tag, push, GitHub release.

.DESCRIPTION
    Teammates get updates from GitHub Releases: the app checks the latest
    release on startup and offers the download page when it's newer than
    the version they run. This script produces exactly such a release:

      1. Checks the git working tree is clean (so the release = a commit).
      2. Writes the new version into src/colormask_mapper/__init__.py.
      3. Runs the test suite. Any failure aborts the release.
      4. Builds dist\ColorMaskMapper.exe.
      5. Commits "Release vX.Y.Z", tags it vX.Y.Z.
      6. Asks for confirmation, then pushes and creates the GitHub release
         with the exe attached (needs the GitHub CLI `gh`, logged in).

    The confirmation in step 6 is the last chance to stop before teammates
    see the release, so it must come from a person. If nobody can answer
    (the script runs from a tool, a CI job, or with input piped in), the
    script refuses to start at all, unless -Yes says publishing without a
    question is intended.

.PARAMETER Version
    The new version, MAJOR.MINOR.PATCH, e.g. 1.2.0.

.PARAMETER Yes
    Publish without asking. Use only when the decision to publish was
    already made, e.g. when an assistant or automation runs the release
    on your explicit request.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\release.ps1 -Version 0.2.0
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\release.ps1 -Version 0.2.0 -Yes
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d+\.\d+\.\d+$')]   # rejects anything that isn't X.Y.Z
    [string]$Version,

    # A [switch] is a true/false flag: present = true, absent = false.
    [switch]$Yes
)

$ErrorActionPreference = "Stop"

# --- 0. can we ask a person? ----------------------------------------------
# Checked first, before anything is changed, so a refused run leaves no
# version bump, commit or tag behind.
#   [Console]::IsInputRedirected: true when keyboard input comes from a pipe
#       or a tool instead of a person at a terminal. Read-Host would then read
#       whatever is in that pipe, which is how the question used to be
#       "answered" without anyone typing.
#   [Environment]::UserInteractive: false for services and scheduled jobs.
$canAsk = [Environment]::UserInteractive -and -not [Console]::IsInputRedirected
if (-not $Yes -and -not $canAsk) {
    Write-Host "This session can't answer the confirmation question (input is redirected or non-interactive)." -ForegroundColor Yellow
    Write-Host "Nothing was changed. Run it in a terminal, or add -Yes if publishing without a question is intended."
    exit 1
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
. "$PSScriptRoot\_conda.ps1"
$py  = Require-EnvPython
$tag = "v$Version"

function Invoke-Checked {
    <# Run a native command and stop the script if it fails. #>
    param([scriptblock]$Block, [string]$What)
    & $Block
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)" }
}

Push-Location $RepoRoot
try {
    # --- 1. sanity checks -------------------------------------------------
    if (git status --porcelain) {
        throw "Working tree has uncommitted changes. Commit or stash them first."
    }
    if (git tag --list $tag) { throw "Tag $tag already exists." }
    if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
        throw "GitHub CLI (gh) not found. Install it: winget install GitHub.cli"
    }

    # --- 2. bump the version (single source of truth) ---------------------
    $init = Join-Path $RepoRoot "src\colormask_mapper\__init__.py"
    $text = [IO.File]::ReadAllText($init)
    $new  = $text -replace '__version__ = "[^"]*"', "__version__ = `"$Version`""
    # .NET's WriteAllText writes UTF-8 *without* a BOM. (Windows PowerShell's
    # Set-Content -Encoding utf8 would add a BOM, an invisible marker that
    # some tools trip over.) It needs a full path: .NET ignores Push-Location.
    [IO.File]::WriteAllText($init, $new)
    Write-Host "Version set to $Version" -ForegroundColor Cyan

    # --- 3. tests ---------------------------------------------------------
    Invoke-Checked { & $py -m pytest -q } "Tests"

    # --- 4. build ---------------------------------------------------------
    Invoke-Checked { powershell -ExecutionPolicy Bypass -File "$PSScriptRoot\build_exe.ps1" } "Build"
    # Piped through Out-String: PowerShell only waits for a window-type exe
    # (built with --windowed) and collects its output when it is piped.
    $built = (& "dist\ColorMaskMapper.exe" --version | Out-String).Trim()
    if ($built -notmatch [regex]::Escape($Version)) { throw "Built exe reports '$built', expected $Version" }

    # --- 5. commit + tag --------------------------------------------------
    Invoke-Checked { git add $init } "git add"
    Invoke-Checked { git commit -m "Release $tag" } "git commit"
    Invoke-Checked { git tag -a $tag -m "Release $tag" } "git tag"

    # --- 6. publish (asks first, unless -Yes) -----------------------------
    if ($Yes) {
        Write-Host "-Yes given: publishing $tag without asking." -ForegroundColor Cyan
        $answer = "y"
    } else {
        $answer = Read-Host "Push $tag and publish the GitHub release now? [y/N]"
    }
    if ($answer -notmatch '^(y|yes)$') {
        Write-Host "Not published. The commit and tag exist locally; run this to publish later:"
        Write-Host "  git push origin HEAD --follow-tags"
        Write-Host "  gh release create $tag dist\ColorMaskMapper.exe --title `"ColorMask Mapper $tag`" --generate-notes"
        exit 0
    }
    Invoke-Checked { git push origin HEAD --follow-tags } "git push"
    # --generate-notes: GitHub writes release notes from the commits since the last tag.
    Invoke-Checked { gh release create $tag "dist\ColorMaskMapper.exe" --title "ColorMask Mapper $tag" --generate-notes } "gh release"
    Write-Host "Released $tag." -ForegroundColor Green
}
finally {
    Pop-Location
}
