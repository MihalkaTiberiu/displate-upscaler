"""Which files to open, and what to call the print file."""

from __future__ import annotations

import re
from pathlib import Path

from displate_upscaler.errors import UpscaleError

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}

# Files this app has already written. Dropping a folder again should not
# upscale those a second time.
_OWN_OUTPUT = re.compile(r"-\d+x\d+-300dpi\.png$", re.IGNORECASE)
_SIZE_SUFFIX = re.compile(r"-\d+x\d+-300dpi$", re.IGNORECASE)


def collect_images(paths: list[Path]) -> list[Path]:
    """Images from the dropped files and folders.

    A folder is one level deep. Pictures already named like a print file
    are skipped so a second drop of the same folder does not redo them.
    """

    found: list[Path] = []
    seen: set[str] = set()
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            candidates = sorted(child for child in path.iterdir() if child.is_file())
        elif path.is_file():
            candidates = [path]
        else:
            continue
        for candidate in candidates:
            if candidate.name.startswith("."):
                continue
            if candidate.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            if _OWN_OUTPUT.search(candidate.name):
                continue
            try:
                key = str(candidate.resolve())
            except OSError:
                key = str(candidate)
            if key in seen:
                continue
            seen.add(key)
            found.append(candidate)
    return found


def output_filename(source: Path, size: tuple[int, int]) -> str:
    stem = _SIZE_SUFFIX.sub("", source.stem).strip().rstrip(" .")
    if not stem:
        stem = "print"
    width, height = size
    return f"{stem}-{width}x{height}-300dpi.png"


def output_path_for(source: Path, size: tuple[int, int], output_dir: Path | None) -> Path:
    """Where to save. Never replaces the original picture."""

    directory = source.parent if output_dir is None else Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    filename = output_filename(source, size)
    return _unique_path(directory, filename, avoid=source)


def _unique_path(directory: Path, filename: str, avoid: Path | None) -> Path:
    dest = directory / filename

    def clashes(path: Path) -> bool:
        if path.exists():
            return True
        if avoid is None:
            return False
        try:
            return path.resolve() == avoid.resolve()
        except OSError:
            return str(path) == str(avoid)

    if not clashes(dest):
        return dest
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    for number in range(2, 10000):
        candidate = directory / f"{stem} ({number}){suffix}"
        if not clashes(candidate):
            return candidate
    raise UpscaleError(f"Too many files already named like {filename}.")
