"""Draw the two small sample pictures. They are examples, not print files."""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples"


def wide(path: Path) -> None:
    image = Image.new("RGB", (960, 540), (64, 130, 196))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 400, 960, 540), fill=(64, 130, 72))
    draw.ellipse((70, 60, 250, 240), fill=(240, 196, 48))
    draw.ellipse((700, 80, 880, 260), fill=(236, 236, 242))
    draw.rectangle((450, 250, 520, 400), fill=(92, 58, 36))
    image.save(path, "PNG")


def tall(path: Path) -> None:
    image = Image.new("RGB", (540, 960), (48, 78, 140))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 700, 540, 960), fill=(58, 110, 64))
    draw.ellipse((150, 80, 390, 320), fill=(240, 196, 48))
    draw.rectangle((240, 500, 310, 700), fill=(92, 58, 36))
    image.save(path, "PNG")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    wide(OUT / "wide-example.png")
    tall(OUT / "tall-example.png")
    print(f"Wrote samples in {OUT}")


if __name__ == "__main__":
    main()
