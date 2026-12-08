from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ICON = ROOT / "assets" / "displate-upscaler.ico"
PNG = ROOT / "assets" / "displate-upscaler.png"
SIZES = {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}


def test_windows_icon_contains_every_size():
    image = Image.open(ICON)
    assert image.format == "ICO"
    assert set(image.info["sizes"]) == SIZES
    assert Image.open(PNG).size == (256, 256)
