"""Download and run the portable Real-ESRGAN ncnn Vulkan upscaler.

The Windows zip from the official Real-ESRGAN v0.2.5.0 release contains
realesrgan-ncnn-vulkan.exe, the OpenMP DLLs, and the model files. It uses
the graphics card through Vulkan. CUDA and Python are not required.

Two details of that 2022 program are easy to get wrong, so they are handled
here on purpose:

- The models folder path must contain the text "models", or the program
  exits with "unknown model dir type".
- realesrgan-x4plus and realesrgan-x4plus-anime are 4× networks. The -s
  value has to be 4. Passing 2 asks the program to write a 2× image from a
  4× network.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from displate_upscaler.constants import REQUIRED_MODELS, model_by_id
from displate_upscaler.errors import Cancelled, UpscaleError
from displate_upscaler.paths import config_dir

# Official release assets. The hashes were computed from those exact files.
WINDOWS_URL = (
    "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
    "realesrgan-ncnn-vulkan-20220424-windows.zip"
)
LINUX_URL = (
    "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"
    "realesrgan-ncnn-vulkan-20220424-ubuntu.zip"
)
WINDOWS_SHA256 = "abc02804e17982a3be33675e4d471e91ea374e65b70167abc09e31acb412802d"
LINUX_SHA256 = "e5aa6eb131234b87c0c51f82b89390f5e3e642b7b70f2b9bbe95b6a285a40c96"

_DEVICE_LINE = re.compile(r"^\[(\d+)\s+(.+?)\]")
_SOFTWARE_RENDERERS = ("llvmpipe", "lavapipe", "swiftshader", "microsoft basic")


@dataclass(frozen=True)
class EnginePackage:
    url: str
    sha256: str
    exe_name: str
    label: str


WINDOWS_PACKAGE = EnginePackage(WINDOWS_URL, WINDOWS_SHA256, "realesrgan-ncnn-vulkan.exe", "Windows")
LINUX_PACKAGE = EnginePackage(LINUX_URL, LINUX_SHA256, "realesrgan-ncnn-vulkan", "Linux")


def package_for_platform(platform: str | None = None) -> EnginePackage:
    system = sys.platform if platform is None else platform
    if system == "win32":
        return WINDOWS_PACKAGE
    if system.startswith("linux"):
        return LINUX_PACKAGE
    raise UpscaleError(
        "The automatic upscaler download is built for Windows. "
        "You can still crop and resize: turn on “Skip AI upscale”."
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def assert_model_path_ok(models_path: str) -> None:
    if "models" not in models_path:
        raise UpscaleError(
            "The upscaler only accepts a models folder whose path contains the word “models”. "
            f"This path does not:\n{models_path}\n"
            "Keep the folder named models, for example D:\\DisplateUpscaler\\engine\\models."
        )
    if len(models_path) > 200:
        raise UpscaleError(
            "The models folder path is too long for the upscaler. "
            "Move the app to a shorter path, for example D:\\DisplateUpscaler."
        )


def validate_scale(model: str, scale: int) -> None:
    info = model_by_id(model)
    if info.kind == "x4" and scale != 4:
        raise UpscaleError(f"The {info.label} model only enlarges 4×.")
    if info.kind == "animevideo" and scale not in (2, 3, 4):
        raise UpscaleError("The faster anime model enlarges 2×, 3×, or 4×.")


def build_command(
    exe: Path,
    input_path: Path,
    output_path: Path,
    models_dir: Path,
    model: str,
    scale: int,
    tile_size: int,
    gpu_id: int | None,
) -> list[str]:
    validate_scale(model, scale)
    if tile_size != 0 and tile_size < 32:
        raise UpscaleError("Tile size has to be 0 (automatic) or at least 32.")
    if gpu_id is not None and gpu_id < 0:
        raise UpscaleError("Graphics card number cannot be negative.")
    models_text = str(Path(models_dir))
    assert_model_path_ok(models_text)
    command = [
        str(exe),
        "-i",
        str(input_path),
        "-o",
        str(output_path),
        "-n",
        model,
        "-s",
        str(int(scale)),
        "-t",
        str(int(tile_size)),
        "-m",
        models_text,
        "-f",
        "png",
        "-j",
        "1:2:2",
        "-v",
    ]
    if gpu_id is not None:
        command.extend(["-g", str(int(gpu_id))])
    return command


def install_zip(zip_path: Path, engine_dir: Path, exe_name: str) -> None:
    """Copy the program, its DLLs, and the models folder out of a release zip."""

    engine_dir = Path(engine_dir)
    engine_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="displate-engine-") as temp:
        extracted = Path(temp)
        with zipfile.ZipFile(zip_path) as archive:
            _safe_extract(archive, extracted)
        exe = _find_named(extracted, exe_name)
        if exe is None:
            raise UpscaleError("The download did not contain the upscaler program.")
        target_exe = engine_dir / exe_name
        shutil.copy2(exe, target_exe)
        try:
            target_exe.chmod(target_exe.stat().st_mode | 0o755)
        except OSError:
            pass
        for sibling in exe.parent.iterdir():
            if sibling.is_file() and sibling.suffix.lower() == ".dll":
                shutil.copy2(sibling, engine_dir / sibling.name)
            elif sibling.is_dir() and sibling.name.lower() == "models":
                destination = engine_dir / "models"
                if destination.exists():
                    shutil.rmtree(destination)
                shutil.copytree(sibling, destination)
    try:
        verify_models(engine_dir / "models")
    except UpscaleError:
        shutil.rmtree(engine_dir / "models", ignore_errors=True)
        target = engine_dir / exe_name
        if target.exists():
            target.unlink()
        raise


def verify_models(models: Path) -> None:
    missing: list[str] = []
    for name in REQUIRED_MODELS:
        param = models / f"{name}.param"
        weights = models / f"{name}.bin"
        if not param.is_file() or not weights.is_file():
            missing.append(name)
            continue
        if not param.read_bytes()[:7] == b"7767517":
            missing.append(name)
            continue
        if weights.stat().st_size < 100_000:
            missing.append(name)
    if missing:
        raise UpscaleError(
            "The upscaler models look incomplete (" + ", ".join(missing) + "). "
            "Download the upscaler again."
        )


def find_install(engine_dir: Path, exe_name: str) -> tuple[Path, Path] | None:
    """Find the program next to this folder, or one or two folders down.

    This does not walk the whole drive. Pointing the engine folder at D:\\
    must not start a search of every file on the disk.
    """

    engine_dir = Path(engine_dir)
    if not engine_dir.is_dir():
        return None
    candidates: list[Path] = []
    direct = engine_dir / exe_name
    if direct.is_file():
        candidates.append(direct)
    try:
        children = list(engine_dir.iterdir())
    except OSError:
        children = []
    for child in children:
        if not child.is_dir() or child.name == "work":
            continue
        nested = child / exe_name
        if nested.is_file():
            candidates.append(nested)
        try:
            grandchildren = list(child.iterdir())
        except OSError:
            continue
        for grandchild in grandchildren:
            if grandchild.is_dir():
                deep = grandchild / exe_name
                if deep.is_file():
                    candidates.append(deep)
    for exe in candidates:
        models = exe.parent / "models"
        try:
            verify_models(models)
        except UpscaleError:
            continue
        return exe, models
    return None


def graphics_cards(log_text: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    seen: set[tuple[int, str]] = set()
    for line in log_text.splitlines():
        match = _DEVICE_LINE.match(line.strip())
        if not match:
            continue
        item = (int(match.group(1)), match.group(2).strip())
        if item not in seen:
            seen.add(item)
            found.append(item)
    return found


def gpu_message(log_text: str, gpu_id: int | None) -> str | None:
    cards = graphics_cards(log_text)
    if not cards:
        return None
    listing = ", ".join(f"{index} {name}" for index, name in cards)
    if len(cards) == 1:
        name = cards[0][1]
        if _software(name):
            return (
                f"The upscaler used “{name}”, which is not your NVIDIA card. "
                "Install the latest NVIDIA driver and try again."
            )
        return f"Graphics card: {name}."
    if gpu_id is not None:
        for index, name in cards:
            if index == gpu_id:
                if _software(name):
                    return (
                        f"Graphics card {gpu_id} is “{name}”, which is not your NVIDIA card. "
                        f"Cards seen: {listing}."
                    )
                return f"Graphics card: {name}."
    return (
        f"More than one graphics card was found ({listing}). "
        "If the upscale is very slow, open More settings and set the graphics card number to the NVIDIA card."
    )


def explain_failure(log_text: str, returncode: int) -> str:
    text = log_text.strip()
    lower = text.lower()
    if "unknown model dir type" in lower:
        return (
            "The upscaler rejected the models folder. "
            "The folder has to be named models and sit next to the upscaler program."
        )
    if "vkcreateinstance failed" in lower or "invalid gpu device" in lower:
        return (
            "The upscaler could not use a graphics card. "
            "Install the latest NVIDIA driver (Vulkan comes with it; you do not need CUDA) and try again. "
            "If a graphics card number is filled in, clear it, or try 0."
        )
    if "invalid tilesize" in lower:
        return "That memory setting is not allowed. Use Normal, Lower memory, Faster, or Automatic."
    if "decode image" in lower:
        return "The upscaler could not read the temporary picture."
    if ".param" in lower and "failed" in lower:
        return "A model file is missing. Use Download upscaler in More settings."
    if not text:
        return (
            f"The upscaler stopped (code {returncode}) without an explanation. "
            "Updating the NVIDIA driver often fixes that."
        )
    tail = "\n".join(text.splitlines()[-12:])
    return "The upscaler failed.\n" + tail


class NcnnEngine:
    def __init__(self, engine_dir: Path, package: EnginePackage | None = None):
        self.engine_dir = Path(engine_dir)
        self.package = package if package is not None else package_for_platform()
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def ready(self) -> bool:
        return find_install(self.engine_dir, self.package.exe_name) is not None

    def download(self, on_progress=None, cancel: threading.Event | None = None) -> None:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        self.engine_dir.mkdir(parents=True, exist_ok=True)
        partial = self.engine_dir / "download.zip.partial"
        archive = self.engine_dir / "download.zip"
        try:
            _download(self.package.url, partial, on_progress, cancel)
            digest = sha256_file(partial)
            if digest.lower() != self.package.sha256.lower():
                raise UpscaleError(
                    "The downloaded upscaler did not match the expected file. "
                    "Nothing was installed. Check your connection and try again, "
                    "or follow the manual steps in the README."
                )
            partial.replace(archive)
            if on_progress is not None:
                on_progress(1.0, "Installing the upscaler…")
            install_zip(archive, self.engine_dir, self.package.exe_name)
        finally:
            partial.unlink(missing_ok=True)
            archive.unlink(missing_ok=True)
        if not self.ready():
            raise UpscaleError("The upscaler installed, but the model files were not where the app expected them.")

    def ensure(self, on_progress=None, cancel: threading.Event | None = None) -> None:
        if self.ready():
            return
        self.download(on_progress=on_progress, cancel=cancel)

    def kill(self) -> None:
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.kill()

    def upscale(
        self,
        image: Image.Image,
        *,
        scale: int,
        model: str,
        tile_size: int,
        gpu_id: int | None,
        on_progress=None,
        on_log=None,
        cancel: threading.Event | None = None,
    ) -> Image.Image:
        del on_progress
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        located = find_install(self.engine_dir, self.package.exe_name)
        if located is None:
            raise UpscaleError(
                "The graphics-card upscaler is not installed. "
                "Use Download upscaler, or turn on Skip AI upscale."
            )
        exe, models = located
        validate_scale(model, scale)
        param, weights = _model_files(models, model, scale)
        if not param.is_file() or not weights.is_file():
            label = model_by_id(model).label
            raise UpscaleError(
                f"The “{label}” model is not in the models folder. "
                "Download the upscaler again, or pick Photos and paintings."
            )
        work_root = self.engine_dir / "work"
        try:
            work_root.mkdir(parents=True, exist_ok=True)
            work = Path(tempfile.mkdtemp(prefix="job-", dir=work_root))
        except OSError as exc:
            raise UpscaleError(
                f"Could not make a temporary folder in {work_root}. "
                "Check that the drive is not full."
            ) from exc
        source = work / "input.png"
        destination = work / "output.png"
        try:
            image.convert("RGB").save(source, format="PNG", compress_level=1)
            command = build_command(exe, source, destination, models, model, scale, tile_size, gpu_id)

            def _on_tool_line(text: str) -> None:
                fraction = None
                from displate_upscaler.progress import fraction_from_tool_line

                fraction = fraction_from_tool_line(text)
                if fraction is not None and on_progress is not None:
                    on_progress(fraction, f"Upscaling on the graphics card… {int(fraction * 100)}%")

            log_text = self._run(command, exe.parent, cancel, on_line=_on_tool_line)
            message = gpu_message(log_text, gpu_id)
            if message and on_log is not None:
                level = "warn" if "not your NVIDIA" in message or "More than one" in message else "info"
                on_log(message, level)
            if not destination.is_file():
                raise UpscaleError(explain_failure(log_text, 1))
            try:
                with Image.open(destination) as opened:
                    opened.load()
                    result = opened.convert("RGB").copy()
            except Exception as exc:
                raise UpscaleError(
                    "The upscaler finished, but the picture it wrote could not be read."
                ) from exc
            return result
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def self_test(self, on_log=None) -> str:
        probe = Image.new("RGB", (64, 64), (200, 60, 40))
        result = self.upscale(
            probe,
            scale=4,
            model="realesrgan-x4plus",
            tile_size=64,
            gpu_id=None,
            on_log=on_log,
        )
        if result.size != (256, 256):
            raise UpscaleError(
                f"The test picture came back {result.size[0]}×{result.size[1]}, expected 256×256."
            )
        return "The graphics card upscaler works."

    def _run(
        self,
        command: list[str],
        cwd: Path,
        cancel: threading.Event | None,
        on_line=None,
    ) -> str:
        hidden = windows_subprocess_kwargs()
        try:
            proc = subprocess.Popen(
                command,
                cwd=str(cwd),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                **hidden,
            )
        except OSError as exc:
            raise UpscaleError(f"Could not start the upscaler. {exc}") from exc
        lines: list[str] = []

        def _drain() -> None:
            if proc.stdout is None:
                return
            for raw in proc.stdout:
                text = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                lines.append(text)
                if on_line is not None and text:
                    try:
                        on_line(text)
                    except Exception:
                        continue

        reader = threading.Thread(target=_drain, daemon=True)
        with self._lock:
            self._proc = proc
        reader.start()
        cancelled = False
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    proc.kill()
                    cancelled = True
                    break
                if proc.poll() is not None:
                    break
                cancel.wait(0.2) if cancel is not None else _sleep_briefly()
        finally:
            if proc.poll() is None:
                proc.kill()
            reader.join(timeout=3)
            with self._lock:
                if self._proc is proc:
                    self._proc = None
        log_text = "\n".join(lines)
        write_run_log(log_text)
        if cancelled:
            raise Cancelled()
        code = proc.returncode if proc.returncode is not None else 1
        if code != 0:
            raise UpscaleError(explain_failure(log_text, code))
        return log_text


def write_run_log(text: str) -> None:
    try:
        directory = config_dir()
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "last-upscaler-log.txt").write_text(text, encoding="utf-8")
    except OSError:
        return


def _download(url: str, dest: Path, on_progress, cancel: threading.Event | None) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "DisplateUpscaler/1.0"})
    try:
        response = urllib.request.urlopen(request, timeout=120)
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise UpscaleError(
            "Could not download the upscaler. Check your internet connection, "
            "or install it by hand using the steps in the README.\n"
            f"{reason}"
        ) from exc
    with response:
        total = int(response.headers.get("Content-Length") or 0)
        got = 0
        with dest.open("wb") as handle:
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                block = response.read(256 * 1024)
                if not block:
                    break
                handle.write(block)
                got += len(block)
                if on_progress is not None:
                    if total:
                        on_progress(min(0.99, got / total), f"Downloading the upscaler… {got * 100 // total}%")
                    else:
                        on_progress(0.0, "Downloading the upscaler…")


def _safe_extract(archive: zipfile.ZipFile, dest: Path) -> None:
    root = dest.resolve()
    for info in archive.infolist():
        target = (dest / info.filename).resolve()
        if target != root and root not in target.parents:
            raise UpscaleError("The download contained an unsafe path and was not installed.")
    archive.extractall(dest)


def _find_named(root: Path, name: str) -> Path | None:
    direct = root / name
    if direct.is_file():
        return direct
    matches = [item for item in root.rglob(name) if item.is_file()]
    return matches[0] if matches else None


def _model_files(models: Path, model: str, scale: int) -> tuple[Path, Path]:
    if model == "realesr-animevideov3":
        stem = f"{model}-x{scale}"
    else:
        stem = model
    return models / f"{stem}.param", models / f"{stem}.bin"


def _software(name: str) -> bool:
    text = name.lower()
    return any(token in text for token in _SOFTWARE_RENDERERS)


CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def windows_subprocess_kwargs() -> dict:
    """Hide any console window a Windows child process would open.

    Off Windows this is empty. Downloads and unzipping stay in Python and
    never call PowerShell or cmd.
    """

    if sys.platform != "win32":
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = 0
    return {"creationflags": CREATE_NO_WINDOW, "startupinfo": startupinfo}


def _sleep_briefly() -> None:
    threading.Event().wait(0.2)
