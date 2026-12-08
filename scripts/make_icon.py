"""Draw the Displate Upscaler icon at every Windows size.

The mark is a metal print frame with an upward arrow. It stays a frame and
an arrow at 16 px, where a wordmark would disappear.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets"
SIZES = (16, 24, 32, 48, 64, 128, 256)

SLATE = (28, 39, 56, 255)
METAL = (186, 196, 206, 255)
METAL_EDGE = (232, 237, 242, 255)
PAPER = (247, 244, 236, 255)
ARROW = (196, 112, 16, 255)


def draw_icon(size: int) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    radius = max(2, size // 5)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=SLATE)

    margin = max(2, round(size * 0.16))
    border = max(1, round(size * 0.075))
    outer = [margin, margin, size - 1 - margin, size - 1 - margin]
    frame_radius = max(1, size // 12)
    draw.rounded_rectangle(outer, radius=frame_radius, fill=METAL)
    if size >= 32:
        highlight = max(1, size // 64)
        draw.line(
            (
                outer[0] + border,
                outer[1] + highlight,
                outer[2] - border,
                outer[1] + highlight,
            ),
            fill=METAL_EDGE,
            width=highlight,
        )
    inner = [
        outer[0] + border,
        outer[1] + border,
        outer[2] - border,
        outer[3] - border,
    ]
    draw.rounded_rectangle(inner, radius=max(1, size // 16), fill=PAPER)
    _draw_arrow(draw, inner, size)
    return image


def _draw_arrow(draw: ImageDraw.ImageDraw, box: list[int], size: int) -> None:
    left, top, right, bottom = box
    width = right - left + 1
    height = bottom - top + 1
    cx = (left + right) / 2
    arrow_w = max(3, int(round(width * 0.50)))
    if arrow_w % 2 == 0:
        arrow_w += 1
    arrow_h = max(4, int(round(height * 0.62)))
    head_h = max(2, int(round(arrow_h * 0.46)))
    stem_w = max(1, arrow_w // 3)
    if stem_w % 2 == 0 and stem_w > 1:
        stem_w -= 1
    top_y = top + (height - arrow_h) / 2
    base_y = top_y + head_h
    draw.polygon(
        [
            (cx, top_y),
            (cx - arrow_w / 2, base_y),
            (cx + arrow_w / 2, base_y),
        ],
        fill=ARROW,
    )
    overlap = max(1, size // 48)
    draw.rectangle(
        (
            cx - stem_w / 2,
            base_y - overlap,
            cx + stem_w / 2,
            top_y + arrow_h,
        ),
        fill=ARROW,
    )


def main() -> None:
    OUT.mkdir(exist_ok=True)
    images = [draw_icon(size) for size in SIZES]
    ico_path = OUT / "displate-upscaler.ico"
    png_path = OUT / "displate-upscaler.png"
    images[-1].save(png_path, format="PNG")
    # The first image must be the largest. Pillow drops any size bigger than it.
    images[-1].save(
        ico_path,
        format="ICO",
        append_images=images[:-1],
        sizes=[(image.width, image.height) for image in images],
    )
    print(f"Wrote {ico_path} and {png_path}")


if __name__ == "__main__":
    main()
