"""Run a list of pictures one after another.

The graphics card handles one picture at a time. A failure is recorded and
the next picture still runs. Stopping skips the rest.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from displate_upscaler.errors import Cancelled
from displate_upscaler.pipeline import JobOptions, Plan, process_image
from displate_upscaler.progress import estimate_remaining, format_eta


@dataclass
class ItemResult:
    source: Path
    output: Path | None
    plan: Plan | None
    error: str | None = None
    cancelled: bool = False


def process_batch(
    paths: list[Path],
    options: JobOptions,
    upscaler,
    output_dir: Path | None = None,
    on_event=None,
    cancel=None,
) -> list[ItemResult]:
    results: list[ItemResult] = []
    total = len(paths)
    completed_seconds: list[float] = []
    for index, source in enumerate(paths):
        if cancel is not None and cancel.is_set():
            results.append(ItemResult(source, None, None, "Stopped.", cancelled=True))
            _emit(on_event, {"kind": "log", "level": "warn", "text": "Stopped before the remaining pictures."})
            break
        file_started = time.monotonic()
        _emit(
            on_event,
            {"kind": "log", "level": "info", "text": f"{source.name}  ({index + 1} of {total})"},
        )
        _emit(
            on_event,
            {"kind": "file_status", "path": str(source), "status": f"Working, {index + 1} of {total}"},
        )

        def on_progress(fraction, status, index=index, source=source, file_started=file_started):
            current = None if fraction is None else float(fraction)
            overall = None if current is None else (index + current) / total
            remaining = estimate_remaining(
                completed_seconds,
                time.monotonic() - file_started,
                current,
                total - index - 1,
            )
            _emit(
                on_event,
                {
                    "kind": "progress",
                    "fraction": overall,
                    "file_fraction": current,
                    "status": status,
                    "eta": format_eta(remaining),
                    "file_index": index + 1,
                    "file_total": total,
                    "path": str(source),
                },
            )

        def on_log(text, level="info"):
            _emit(on_event, {"kind": "log", "level": level, "text": text})

        try:
            destination, plan = process_image(
                source,
                options,
                upscaler=upscaler,
                output_dir=output_dir,
                on_progress=on_progress,
                on_log=on_log,
                cancel=cancel,
            )
        except Cancelled:
            results.append(ItemResult(source, None, None, "Stopped.", cancelled=True))
            _emit(on_event, {"kind": "log", "level": "warn", "text": "Stopped."})
            break
        except Exception as exc:
            results.append(ItemResult(source, None, None, str(exc)))
            _emit(on_event, {"kind": "log", "level": "error", "text": f"{source.name}: {exc}"})
            _emit(on_event, {"kind": "file_status", "path": str(source), "status": "Failed"})
            continue
        results.append(ItemResult(source, destination, plan, None))
        completed_seconds.append(time.monotonic() - file_started)
        _emit(on_event, {"kind": "file_done", "source": source, "output": destination, "plan": plan})
        _emit(on_event, {"kind": "file_status", "path": str(source), "status": "Saved"})
    return results


def _emit(on_event, event: dict) -> None:
    if on_event is not None:
        on_event(event)
