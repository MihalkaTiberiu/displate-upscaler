"""Command line entry. With no arguments, the window opens."""

from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path

from displate_upscaler import __version__
from displate_upscaler.batch import process_batch
from displate_upscaler.engine import NcnnEngine
from displate_upscaler.errors import Cancelled, UpscaleError
from displate_upscaler.files import collect_images
from displate_upscaler.paths import application_dir, config_dir
from displate_upscaler.pipeline import JobOptions, plan_job, read_display_size
from displate_upscaler.settings import load_settings, parse_gpu


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except Cancelled:
        print("Stopped.", file=sys.stderr)
        return 1
    except UpscaleError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        return 1
    except Exception:
        text = traceback.format_exc()
        _write_crash(text)
        print(text, file=sys.stderr)
        return 1


def _main(argv: list[str] | None) -> int:
    parser = argparse.ArgumentParser(
        prog="displate-upscaler",
        description="Make Displate print files: 2900×4060 or 4060×2900 PNG at 300 DPI.",
    )
    parser.add_argument("images", nargs="*", help="Picture files or a folder of pictures.")
    parser.add_argument("--output-dir", type=Path, help="Folder for the print files. Default: next to each picture.")
    parser.add_argument("--model", default=None, help="Model id. Default: realesrgan-x4plus.")
    parser.add_argument("--orientation", choices=("auto", "portrait", "landscape"), default="auto")
    parser.add_argument("--crop-x", type=float, default=50, help="Horizontal crop position, 0 left to 100 right.")
    parser.add_argument("--crop-y", type=float, default=50, help="Vertical crop position, 0 top to 100 bottom.")
    parser.add_argument("--skip-ai", action="store_true", help="Only crop and resize. Do not use the graphics card.")
    parser.add_argument("--grain", type=float, default=0, help="Light grain strength, 0 (off) to 100.")
    parser.add_argument("--tile", type=int, default=256, help="Tile size: 0, 128, 256, or 512. Default 256.")
    parser.add_argument("--gpu", default="", help="Graphics card number, or blank for automatic.")
    parser.add_argument("--engine-dir", type=Path, help="Folder for the upscaler program and models.")
    parser.add_argument("--plan", action="store_true", help="Show what would happen, and do not write files.")
    parser.add_argument("--download-engine", action="store_true", help="Download the upscaler and exit.")
    parser.add_argument("--self-test", action="store_true", help="Upscale a tiny test picture and exit.")
    parser.add_argument("--version", action="version", version=f"Displate Upscaler {__version__}")
    args = parser.parse_args(argv)

    settings = load_settings()
    engine_dir = args.engine_dir.expanduser() if args.engine_dir else settings.resolved_engine_dir()
    engine = NcnnEngine(engine_dir)

    if args.download_engine:
        print(f"Downloading the upscaler (about 45 MB) into:\n{engine.engine_dir}")
        engine.download(on_progress=lambda _fraction, message: print(message))
        print("The upscaler is installed.")
        return 0

    if args.self_test:
        print(engine.self_test(on_log=lambda text, _level: print(text)))
        return 0

    images = collect_images([Path(item) for item in args.images])
    if not images and not args.images:
        from displate_upscaler.app import run_app

        run_app()
        return 0
    if args.images and not images:
        print("No pictures found. Use PNG, JPG, WEBP, BMP, or TIFF.", file=sys.stderr)
        return 1

    options = JobOptions(
        model=args.model or settings.model,
        orientation=args.orientation,
        h_pos=args.crop_x,
        v_pos=args.crop_y,
        skip_ai=args.skip_ai,
        grain_enabled=args.grain > 0,
        grain_strength=args.grain if args.grain > 0 else 15.0,
        tile_size=args.tile,
        gpu_id=parse_gpu(args.gpu),
    )

    if args.plan:
        failed = False
        for path in images:
            try:
                width, height = read_display_size(path)
                plan = plan_job(width, height, options)
            except UpscaleError as exc:
                print(f"{path.name}: {exc}", file=sys.stderr)
                failed = True
                continue
            print(f"{path.name}: {plan.summary()}")
            for note in plan.notes:
                print(f"  {note}")
            for warning in plan.warnings:
                print(f"  Warning: {warning}")
        return 1 if failed else 0

    if _needs_engine(images, options) and not engine.ready():
        print(f"Downloading the upscaler (about 45 MB) into:\n{engine.engine_dir}")
        engine.download(on_progress=lambda _fraction, message: print(message))
        print("The upscaler is installed.")

    def on_event(event: dict) -> None:
        if event.get("kind") == "log":
            print(event.get("text", ""))
        elif event.get("kind") == "progress" and event.get("status"):
            print(event["status"])

    results = process_batch(
        images,
        options,
        engine,
        output_dir=args.output_dir,
        on_event=on_event,
    )
    failures = [item for item in results if item.error]
    return 1 if failures else 0


def _needs_engine(images: list[Path], options: JobOptions) -> bool:
    for path in images:
        try:
            width, height = read_display_size(path)
            plan = plan_job(width, height, options)
        except UpscaleError:
            continue
        if plan.ai_scale:
            return True
    return False


def _write_crash(text: str) -> None:
    for folder in (config_dir(), application_dir()):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "crash-log.txt").write_text(text, encoding="utf-8")
        except OSError:
            continue
