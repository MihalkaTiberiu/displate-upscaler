from pathlib import Path

from PIL import Image

from displate_upscaler.cli import main
from displate_upscaler.settings import Settings, load_settings, save_settings, settings_path


def test_plan_prints_the_print_size_and_the_warning(tmp_path: Path, capsys):
    picture = tmp_path / "wide.png"
    Image.new("RGB", (1280, 720), "white").save(picture)
    assert main(["--plan", str(picture)]) == 0
    output = capsys.readouterr().out
    assert "4060×2900" in output or "4060x2900" in output
    assert "Displate" in output


def test_settings_roundtrip_and_bad_values_fall_back():
    save_settings(Settings(model="realesrgan-x4plus-anime", tile_size=128, grain=True, gpu="0"))
    loaded = load_settings()
    assert loaded.model == "realesrgan-x4plus-anime"
    assert loaded.tile_size == 128
    assert loaded.grain is True
    assert loaded.gpu == "0"

    path = settings_path()
    path.write_text('{"model": "nope", "tile_size": 999, "orientation": "sideways"}', encoding="utf-8")
    loaded = load_settings()
    assert loaded.model == "realesrgan-x4plus"
    assert loaded.tile_size == 256
    assert loaded.orientation == "auto"
