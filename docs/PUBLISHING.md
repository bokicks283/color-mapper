# Publishing guide

How to release a new version. One script does most of it, and it asks before anything goes public.

**As soon as a release is published, every running copy of the app offers it to its user.** So test first.

## Before the first time

- Set up the project as in the [build guide](BUILD.md).
- Install the GitHub command line tool and log in: `winget install GitHub.cli`, then `gh auth login`.
- You need write access to the repository.

## 1. Choose the version number

Versions are `MAJOR.MINOR.PATCH`, for example `0.3.0`.

| Change | Example |
|---|---|
| only fixes | 0.3.0 → 0.3.1 |
| new features | 0.3.1 → 0.4.0 |
| old project files or scripts stop working | 0.4.0 → 1.0.0 |

The number has to be higher than the last release, or the app won't offer it. Don't change it in the code yourself; the script does that.

## 2. Prepare

- [ ] Everything for this release is merged, and you're on an up-to-date `main`. The script publishes **the branch you're on**.
- [ ] `pytest` and `pyright` pass.
- [ ] You built the exe and tried it by hand: open, edit, export, save and load a project, and one run from the terminal.
- [ ] [CHANGELOG.md](../CHANGELOG.md) describes the version and has today's date instead of "not released yet".
- [ ] The note about the unreleased version is gone from [README.md](../README.md), if there is one.
- [ ] All of that is committed. The script stops if there are uncommitted changes.
- [ ] No copy of `dist\ColorMaskMapper.exe` is running.

## 3. Release

```powershell
powershell -ExecutionPolicy Bypass -File scripts\release.ps1 -Version 0.3.0
```

The script:

1. checks that everything is committed, the tag is new and `gh` is installed
2. writes the version into `src/colormask_mapper/__init__.py`
3. runs the tests
4. builds the exe, checks that it reports the new version, and writes its checksum to `ColorMaskMapper.exe.sha256`
5. commits "Release v0.3.0" and tags it `v0.3.0`
6. **asks whether to publish.** Nothing has left your PC so far
7. pushes the commit and the tag, and creates the GitHub release with the exe and the checksum

It needs someone to answer the question, so it refuses to start where nobody can, for example in an automated job. `-Yes` publishes without asking; use it only if that's really what you want.

## 4. Check it

- [ ] The [release page](https://github.com/bokicks283/colormask-mapper/releases/latest) shows the new version with **both** files. Without the checksum, the app can't update itself.
- [ ] The release notes make sense. GitHub writes them from the merged pull requests; copy the changelog entry in if it's clearer.
- [ ] An older copy of the app offers the update and installs it. This works from version 0.3.0 on.

## If something goes wrong

**The script stopped before step 5** (a test or the build failed). Only the version number was changed. Put it back, fix the problem, commit and start again:

```powershell
git restore src/colormask_mapper/__init__.py
```

**You answered "no".** The commit and the tag exist only on your PC. To publish later, run the two commands the script printed. To drop them instead, check with `git log -1` that the last commit is "Release v0.3.0", then:

```powershell
git tag -d v0.3.0
git reset --hard HEAD~1      # removes the last commit and any uncommitted changes
```

**The push worked, but creating the release failed.** Create it by hand:

```powershell
gh release create v0.3.0 dist\ColorMaskMapper.exe dist\ColorMaskMapper.exe.sha256 --title "ColorMask Mapper v0.3.0" --generate-notes
```

**The published version is broken.** Publish a fixed version with a higher number as soon as you can, because people who already updated only get newer versions. Until then, stop it from being offered to others:

```powershell
gh release edit v0.3.0 --prerelease
```

The app ignores pre-releases and goes back to the last normal release. Don't replace the exe of a published release: its checksum wouldn't match anymore, and nobody could tell the two versions apart.

## How the app finds updates

The app asks GitHub for the latest release and compares its tag with its own version. It downloads the file named `ColorMaskMapper.exe` and verifies it with `ColorMaskMapper.exe.sha256`, so don't rename them. [How it works](HOW_IT_WORKS.md#9-packaging-and-updates) explains the details.
