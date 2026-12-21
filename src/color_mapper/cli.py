"""cli.py - the command-line interface (`color-mapper ...`).

How this fits in
----------------
``pyproject.toml`` maps the ``color-mapper`` command to :func:`main`.
The .exe also lands here whenever it's started *with* arguments.
All real work is done by :class:`core.ColorMapProject`; this file only:

1. parses arguments (``argparse``),
2. expands folders into image files,
3. runs Auto Assign or re-applies a saved project for each image,
4. prints a short summary.

Examples::

    color-mapper crate.png
    color-mapper crate.png -o out -k 6 --reconstruction
    color-mapper textures/ --mapping crate.cmap          # batch, same channels
    color-mapper sign.png --ignore-alpha
    color-mapper planks.png --detail-balance 0.5        # favour grain/detail
    color-mapper crate.png --format tga                 # crate_mask.tga
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import APP_NAME, __version__, updater
from .core import IMAGE_FORMATS, MAX_GROUPS, ColorMapProject, Settings

IMAGE_EXTS = {".png", ".tga", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
# Our own outputs, which must never be re-processed when a folder is batch-run.
OUTPUT_MARKERS = ("_mask.", "_reconstruction.")


def build_parser() -> argparse.ArgumentParser:
    """Describe every option. argparse generates ``--help`` from this."""
    p = argparse.ArgumentParser(
        prog="color-mapper",
        description=f"{APP_NAME}: convert textures into 8-color RGBCMYWK material-ID masks "
                    "and export each channel's color as hex.",
        epilog="Run with no arguments (or use color-mapper-gui) to open the editor window.",
    )
    p.add_argument("inputs", nargs="*", type=Path,
                   help="image files and/or folders of images")
    p.add_argument("--batch", type=Path, action="append", default=[], metavar="FOLDER",
                   help="process every image in FOLDER (same as passing the folder as an input)")
    p.add_argument("-o", "--out", type=Path,
                   help="output folder (default: next to each input image)")
    p.add_argument("-k", "--channels", type=int, default=8, metavar="K",
                   help=f"number of channels to auto-assign, 1-{MAX_GROUPS} (default 8)")
    # Older name, kept so existing scripts keep working; hidden from --help.
    # (The code and project files still say "group": see HOW_IT_WORKS.md.)
    p.add_argument("--groups", type=int, dest="channels", help=argparse.SUPPRESS)
    p.add_argument("--mapping", type=Path, metavar="PROJECT.cmap",
                   help="use the channels of a saved project (.cmap, or .cmproj.json from "
                        "before 1.0) instead of auto-assigning")

    # A "mutually exclusive group": argparse errors if both are given.
    alpha = p.add_mutually_exclusive_group()
    alpha.add_argument("--alpha-threshold", type=int, default=None, metavar="N",
                       help="pixels with alpha below N (0-255) are treated as transparent: "
                            "ignored when assigning channels, alpha kept in the output (default 8)")
    alpha.add_argument("--alpha-data", action="store_true",
                       help="the alpha isn't transparency but other data (roughness, height...): "
                            "every pixel counts and the alpha is copied to the mask unchanged")
    alpha.add_argument("--ignore-alpha", action="store_true",
                       help="treat every pixel as opaque and output a fully opaque mask")

    p.add_argument("--detail-balance", type=float, default=1.0, metavar="L",
                   help="Auto Assign trade-off, 0 or more: lower keeps more detail "
                        "(grain, borders), higher keeps channel colors more accurate (default 1.0)")
    p.add_argument("--seed", type=int, default=0, help="random seed for Auto Assign (default 0)")
    p.add_argument("--format", choices=list(IMAGE_FORMATS), default="png", type=str.lower,
                   help="file type of the exported mask/reconstruction images; all are "
                        "lossless (default png)")
    p.add_argument("--tga-rle", action="store_true",
                   help="compress TGA output with run-length encoding (still lossless)")
    p.add_argument("--reconstruction", action="store_true",
                   help="also save <name>_reconstruction.<ext> (preview of the final look)")
    p.add_argument("--no-project", action="store_true",
                   help="don't write the <name>.cmap project file")
    p.add_argument("--check-update", action="store_true",
                   help="check GitHub for a newer version and exit")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def collect_images(paths: list[Path]) -> list[Path]:
    """Turn a mix of files and folders into a sorted list of image files."""
    found: list[Path] = []
    for path in paths:
        if path.is_dir():
            found.extend(f for f in sorted(path.iterdir())
                         if f.suffix.lower() in IMAGE_EXTS
                         and not any(m in f.name for m in OUTPUT_MARKERS))
        elif path.is_file():
            found.append(path)
        else:
            raise FileNotFoundError(f"Not found: {path}")
    return found


def run_update_check() -> int:
    """Handle ``--check-update``. Returns the process exit code."""
    try:
        info = updater.check_for_update()
    except Exception as exc:   # network problems shouldn't crash with a traceback
        print(f"Could not check for updates: {exc}", file=sys.stderr)
        return 1
    if info:
        print(f"A new version is available: {info.latest_version} (you have {__version__})")
        print(f"Download: {info.url}")
    else:
        print(f"You're up to date ({__version__}).")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point. ``argv`` lets tests call ``main([...])`` directly.

    Returns an exit code: 0 = success, 1 = some images failed, 2 = bad usage.
    (Shells and scripts read this to know whether the command worked.)
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.check_update:
        return run_update_check()

    inputs = list(args.inputs) + list(args.batch)
    if not inputs:
        parser.print_help()
        return 2

    settings = Settings(
        k=args.channels,
        alpha_threshold=8 if args.alpha_threshold is None else args.alpha_threshold,
        alpha_mode="ignore" if args.ignore_alpha else "data" if args.alpha_data else "transparency",
        seed=args.seed,
        detail_balance=args.detail_balance,
        image_format=args.format,
    )
    try:
        settings.validate()
        images = collect_images(inputs)
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))         # prints usage + message, exits with code 2
    if not images:
        print("No images found.", file=sys.stderr)
        return 2

    failures = 0
    for path in images:
        try:
            # Give each image its own copy of the settings (the project may
            # change them, e.g. when a mapping file carries its own).
            proj = ColorMapProject.from_file(path, Settings(**vars(settings)))
            if args.mapping:
                missing = proj.apply_project(args.mapping, apply_settings=False)
                how = f"mapping applied ({missing} new colors matched to nearest)"
            else:
                proj.auto_group()
                how = "auto-assigned"
            out_dir = args.out or path.parent
            paths = proj.export(out_dir, save_project=not args.no_project,
                                save_reconstruction=args.reconstruction,
                                tga_rle=args.tga_rle)
        except Exception as exc:
            failures += 1
            print(f"[FAIL] {path}: {exc}", file=sys.stderr)
            continue

        print(f"[OK]   {path.name}: {len(proj.colors)} colors -> {proj.num_groups} channels, {how}")
        for g in proj.groups():
            print(f"         {g.slot}  #{'%02X%02X%02X' % proj.output_rgb(g.index)}  {g.coverage * 100:6.2f}%  "
                  f"({len(g.member_idx)} colors)")
        print(f"         {proj.fidelity_text()}")
        print(f"         -> {paths['mask']}")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
