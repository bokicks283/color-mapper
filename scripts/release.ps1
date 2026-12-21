<#
.SYNOPSIS
    Publish a new version: bump, test, build, tag, push, GitHub release.

.DESCRIPTION
    Teammates get updates from GitHub Releases: the app checks the latest
    release on startup and offers to update itself when it's newer than
    the version they run. This script produces exactly such a release:

      1. Checks that the version can follow the last release (semantic
         versioning), and that the git working tree is clean (so the
         release = a commit).
      2. Writes the new version into src/color_mapper/__init__.py.
      3. Runs the test suite. Any failure aborts the release.
      4. Builds dist\ColorMapper.exe, and a .sha256 file with its checksum.
         Also a copy named ColorMaskMapper.exe (the name before 1.0), so that
         0.x copies of the app find the update.
      5. Commits "Release vX.Y.Z", tags it vX.Y.Z.
      6. Asks for confirmation, then pushes and creates the GitHub release
         with the exe and the checksum attached (needs the GitHub CLI `gh`, logged in).

    The confirmation in step 6 is the last chance to stop before teammates
    see the release, so it must come from a person. If nobody can answer
    (the script runs from a tool, a CI job, or with input piped in), the
    script refuses to start at all, unless -Yes says publishing without a
    question is intended.

.PARAMETER Version
    The new version, MAJOR.MINOR.PATCH, e.g. 1.2.0. It must be the next
    patch, minor or major version after the last release.
    docs/PUBLISHING.md explains which one to choose.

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
    # Rejects anything that isn't X.Y.Z. Semantic versioning forbids leading
    # zeros, such as 1.02.0.
    [ValidatePattern('^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$')]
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
    # The new version must follow the last release directly: raise one number
    # by one and set the ones after it to 0. That catches typos (0.5.0 after
    # 0.3.0) and lower numbers, which the app would never offer as an update.
    # [version] compares number by number, so 0.10.0 is higher than 0.9.0.
    $last = git tag --list "v*" | Where-Object { $_ -match '^v\d+\.\d+\.\d+$' } |
        ForEach-Object { [version]$_.Substring(1) } | Sort-Object | Select-Object -Last 1
    if ($last) {
        $allowed = @(
            "$($last.Major).$($last.Minor).$($last.Build + 1)"   # patch (.NET calls it Build)
            "$($last.Major).$($last.Minor + 1).0"                # minor
            "$($last.Major + 1).0.0"                             # major
        )
        if ($allowed -notcontains $Version) {
            throw "$Version can't follow $last. Use $($allowed[0]) (only fixes), $($allowed[1]) (new features) or $($allowed[2]) (major). See docs/PUBLISHING.md."
        }
    }
    if (git status --porcelain) {
        throw "Working tree has uncommitted changes. Commit or stash them first."
    }
    if (git tag --list $tag) { throw "Tag $tag already exists." }
    if (-not (Get-Command gh -ErrorAction SilentlyContinue)) {
        throw "GitHub CLI (gh) not found. Install it: winget install GitHub.cli"
    }

    # --- 2. bump the version (single source of truth) ---------------------
    $init = Join-Path $RepoRoot "src\color_mapper\__init__.py"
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
    $built = (& "dist\ColorMapper.exe" --version | Out-String).Trim()
    if ($built -notmatch [regex]::Escape($Version)) { throw "Built exe reports '$built', expected $Version" }
    # The checksum lets the app verify its download before it updates itself
    # (see updater.py). Format, as other tools use it: "<hash>  <file name>".
    $exePath = Join-Path $RepoRoot "dist\ColorMapper.exe"
    $hash = (Get-FileHash -Algorithm SHA256 $exePath).Hash.ToLower()
    [IO.File]::WriteAllText("$exePath.sha256", "$hash  ColorMapper.exe`n")
    Write-Host "SHA-256: $hash"
    # The same file under the old name, for copies from before 1.0 (see
    # OLD_EXE_NAME in updater.py). Keep this until 2.0.
    $oldPath = Join-Path $RepoRoot "dist\ColorMaskMapper.exe"
    Copy-Item $exePath $oldPath -Force
    [IO.File]::WriteAllText("$oldPath.sha256", "$hash  ColorMaskMapper.exe`n")
    $assets = @($exePath, "$exePath.sha256", $oldPath, "$oldPath.sha256")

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
        Write-Host "  gh release create $tag $($assets -join ' ') --title `"Color Mapper $tag`" --generate-notes"
        exit 0
    }
    Invoke-Checked { git push origin HEAD --follow-tags } "git push"
    # --generate-notes: GitHub writes release notes from the commits since the last tag.
    Invoke-Checked { gh release create $tag @assets --title "Color Mapper $tag" --generate-notes } "gh release"
    Write-Host "Released $tag." -ForegroundColor Green
}
finally {
    Pop-Location
}
