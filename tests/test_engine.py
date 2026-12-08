import io
import threading
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from displate_upscaler.engine import (
    NcnnEngine,
    WINDOWS_PACKAGE,
    assert_model_path_ok,
    build_command,
    explain_failure,
    find_install,
    gpu_message,
    install_zip,
    package_for_platform,
    sha256_file,
    validate_scale,
)
from displate_upscaler.errors import Cancelled, UpscaleError


def test_package_is_the_official_windows_release():
    package = package_for_platform("win32")
    assert package.exe_name == "realesrgan-ncnn-vulkan.exe"
    assert package.url == WINDOWS_PACKAGE.url
    assert package.url.startswith("https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/")
    assert len(package.sha256) == 64


def test_pinned_hash_matches_the_release_zip():
    zip_path = Path("/tmp/realesrgan-ncnn-vulkan-20220424-windows.zip")
    if not zip_path.is_file():
        pytest.skip("official zip is not on this machine")
    assert sha256_file(zip_path) == WINDOWS_PACKAGE.sha256


def test_model_path_rules():
    assert_model_path_ok(r"D:\DisplateUpscaler\engine\models")
    with pytest.raises(UpscaleError, match="models"):
        assert_model_path_ok(r"D:\DisplateUpscaler\engine\weights")
    with pytest.raises(UpscaleError, match="too long"):
        assert_model_path_ok("D:/models/" + ("a" * 220))


def test_x4_models_cannot_be_asked_for_2x():
    validate_scale("realesrgan-x4plus", 4)
    validate_scale("realesr-animevideov3", 2)
    with pytest.raises(UpscaleError):
        validate_scale("realesrgan-x4plus", 2)
    with pytest.raises(UpscaleError):
        validate_scale("realesrgan-x4plus-anime", 3)


def test_command_uses_4x_png_and_omits_gpu_when_automatic():
    command = build_command(
        Path("realesrgan-ncnn-vulkan.exe"),
        Path("in.png"),
        Path("out.png"),
        Path(r"D:\DisplateUpscaler\engine\models"),
        "realesrgan-x4plus",
        4,
        256,
        None,
    )
    assert command[command.index("-n") + 1] == "realesrgan-x4plus"
    assert command[command.index("-s") + 1] == "4"
    assert command[command.index("-t") + 1] == "256"
    assert command[command.index("-f") + 1] == "png"
    assert command[command.index("-j") + 1] == "1:2:2"
    assert "-v" in command
    assert "-g" not in command
    assert "models" in command[command.index("-m") + 1]

    forced = build_command(
        Path("realesrgan-ncnn-vulkan.exe"),
        Path("in.png"),
        Path("out.png"),
        Path(r"D:\DisplateUpscaler\engine\models"),
        "realesr-animevideov3",
        2,
        0,
        0,
    )
    assert forced[forced.index("-s") + 1] == "2"
    assert forced[forced.index("-g") + 1] == "0"
    assert forced[forced.index("-t") + 1] == "0"


def test_gpu_message_names_the_card_and_warns_about_software():
    log = "[0 NVIDIA GeForce RTX 4060]  queueC=2 queueG=1\n"
    assert gpu_message(log, None) == "Graphics card: NVIDIA GeForce RTX 4060."
    software = "[0 llvmpipe (LLVM 12.0.0)]  queueC=1\n"
    message = gpu_message(software, None)
    assert message is not None
    assert "not your NVIDIA" in message


def test_vulkan_failure_is_explained_in_plain_language():
    text = explain_failure("vkCreateInstance failed -9\ninvalid gpu device\n", 1)
    assert "NVIDIA" in text
    assert "CUDA" in text


def _fake_install(engine_dir: Path, exe_name: str) -> None:
    models = engine_dir / "models"
    models.mkdir(parents=True)
    for name in ("realesrgan-x4plus", "realesrgan-x4plus-anime"):
        (models / f"{name}.param").write_bytes(b"7767517\n1 1\n")
        (models / f"{name}.bin").write_bytes(b"0" * 100_001)
    exe = engine_dir / exe_name
    exe.write_bytes(b"fake")
    exe.chmod(0o755)


def test_install_zip_keeps_the_program_and_drops_the_demo(tmp_path: Path):
    archive_path = tmp_path / "engine.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("nested/realesrgan-ncnn-vulkan.exe", b"program")
        archive.writestr("nested/vcomp140.dll", b"dll")
        archive.writestr("nested/onepiece_demo.mp4", b"video")
        archive.writestr("nested/models/realesrgan-x4plus.param", b"7767517\n")
        archive.writestr("nested/models/realesrgan-x4plus.bin", b"0" * 100_001)
        archive.writestr("nested/models/realesrgan-x4plus-anime.param", b"7767517\n")
        archive.writestr("nested/models/realesrgan-x4plus-anime.bin", b"0" * 100_001)
    engine_dir = tmp_path / "engine"
    install_zip(archive_path, engine_dir, "realesrgan-ncnn-vulkan.exe")
    assert (engine_dir / "realesrgan-ncnn-vulkan.exe").is_file()
    assert (engine_dir / "vcomp140.dll").is_file()
    assert not (engine_dir / "onepiece_demo.mp4").exists()
    assert find_install(engine_dir, "realesrgan-ncnn-vulkan.exe") is not None


def test_unsafe_zip_is_refused(tmp_path: Path):
    archive_path = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        info = zipfile.ZipInfo("../evil.exe")
        archive.writestr(info, b"nope")
    with pytest.raises(UpscaleError, match="unsafe"):
        install_zip(archive_path, tmp_path / "engine", "realesrgan-ncnn-vulkan.exe")


def test_official_windows_zip_installs_the_real_models(tmp_path: Path):
    zip_path = Path("/tmp/realesrgan-ncnn-vulkan-20220424-windows.zip")
    if not zip_path.is_file():
        pytest.skip("official zip is not on this machine")
    engine_dir = tmp_path / "engine"
    install_zip(zip_path, engine_dir, "realesrgan-ncnn-vulkan.exe")
    exe, models = find_install(engine_dir, "realesrgan-ncnn-vulkan.exe")
    assert exe.name == "realesrgan-ncnn-vulkan.exe"
    assert (engine_dir / "vcomp140.dll").is_file()
    assert (models / "realesrgan-x4plus.param").read_bytes().startswith(b"7767517")
    assert (models / "realesrgan-x4plus.bin").stat().st_size > 1_000_000
    assert (models / "realesrgan-x4plus-anime.param").is_file()
    assert (models / "realesr-animevideov3-x2.param").is_file()
    assert (models / "realesr-animevideov3-x4.bin").is_file()
    assert not (engine_dir / "onepiece_demo.mp4").exists()


class _Done:
    def __init__(self, text: bytes):
        self.returncode = None
        self.stdout = io.BytesIO(text)
        self.killed = False

    def poll(self):
        self.returncode = 0
        return 0

    def kill(self):
        self.killed = True
        self.returncode = -9


class _Hanging:
    def __init__(self):
        self.returncode = None
        self.stdout = io.BytesIO(b"")
        self.killed = False

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


def test_upscale_runs_the_expected_command(tmp_path: Path, monkeypatch):
    exe_name = package_for_platform().exe_name
    engine_dir = tmp_path / "engine"
    _fake_install(engine_dir, exe_name)
    captured = {}

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured["cwd"] = kwargs["cwd"]
        output = Path(command[command.index("-o") + 1])
        with Image.open(command[command.index("-i") + 1]) as source:
            width, height = source.size
        scale = int(command[command.index("-s") + 1])
        Image.new("RGB", (width * scale, height * scale), (9, 8, 7)).save(output)
        return _Done(b"[0 NVIDIA GeForce RTX 4060]  queueC=2\n")

    monkeypatch.setattr("displate_upscaler.engine.subprocess.Popen", fake_popen)
    engine = NcnnEngine(engine_dir)
    result = engine.upscale(
        Image.new("RGB", (12, 8), "white"),
        scale=4,
        model="realesrgan-x4plus",
        tile_size=256,
        gpu_id=None,
    )
    assert result.size == (48, 32)
    assert result.getpixel((0, 0)) == (9, 8, 7)
    assert captured["command"][captured["command"].index("-n") + 1] == "realesrgan-x4plus"
    assert captured["command"][captured["command"].index("-s") + 1] == "4"
    assert Path(captured["cwd"]) == engine_dir
    assert (tmp_path / "config" / "last-upscaler-log.txt").is_file()


def test_cancel_does_not_start_the_program(tmp_path: Path, monkeypatch):
    exe_name = package_for_platform().exe_name
    engine_dir = tmp_path / "engine"
    _fake_install(engine_dir, exe_name)
    monkeypatch.setattr(
        "displate_upscaler.engine.subprocess.Popen",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("should not start")),
    )
    cancel = threading.Event()
    cancel.set()
    engine = NcnnEngine(engine_dir)
    with pytest.raises(Cancelled):
        engine.upscale(
            Image.new("RGB", (8, 8), "white"),
            scale=4,
            model="realesrgan-x4plus",
            tile_size=64,
            gpu_id=None,
            cancel=cancel,
        )


def test_cancel_kills_a_running_upscale(tmp_path: Path, monkeypatch):
    exe_name = package_for_platform().exe_name
    engine_dir = tmp_path / "engine"
    _fake_install(engine_dir, exe_name)
    hanging = _Hanging()

    def fake_popen(command, **kwargs):
        del command, kwargs
        return hanging

    monkeypatch.setattr("displate_upscaler.engine.subprocess.Popen", fake_popen)
    cancel = threading.Event()

    def stop_soon():
        threading.Event().wait(0.3)
        cancel.set()

    threading.Thread(target=stop_soon, daemon=True).start()
    engine = NcnnEngine(engine_dir)
    with pytest.raises(Cancelled):
        engine.upscale(
            Image.new("RGB", (8, 8), "white"),
            scale=4,
            model="realesrgan-x4plus",
            tile_size=64,
            gpu_id=None,
            cancel=cancel,
        )
    assert hanging.killed
