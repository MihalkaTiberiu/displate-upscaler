"""Very light film grain.

This is off unless the person asks for it. It is not a sharpen or an
"enhance" filter. A little monochrome noise breaks up the flat, plastic
look an AI upscale can leave behind.
"""

from __future__ import annotations

from PIL import Image


def apply_film_grain(image: Image.Image, strength: float, seed: int | None = None) -> Image.Image:
    """Return a copy with light grain. Strength is 0–100. Zero returns a copy."""

    try:
        amount = float(strength)
    except (TypeError, ValueError):
        amount = 0.0
    if amount != amount or amount <= 0:  # NaN or off
        return image.copy()
    amount = min(100.0, amount)

    # Strength 15 is the suggested "light" setting: about sigma 2.4, then
    # softened. Strength 100 is clearly visible and still capped.
    sigma = min(12.0, 2.4 * (amount / 15.0))
    if sigma <= 0:
        return image.copy()

    import numpy as np

    source = image.convert("RGB")
    pixels = np.array(source, dtype=np.float32)
    height, width = pixels.shape[:2]
    generator = np.random.default_rng(seed)
    noise = generator.normal(0.0, sigma, size=(height, width)).astype(np.float32)
    noise = _soften(noise)

    # Keep a little grain in highlights and shadows, more in the midtones.
    luma = pixels.mean(axis=2, keepdims=True) / 255.0
    mask = np.clip(1.0 - np.abs(luma - 0.5) * 1.2, 0.45, 1.0)
    pixels += noise[:, :, None] * mask
    np.clip(pixels, 0, 255, out=pixels)
    return Image.fromarray(pixels.astype(np.uint8), mode="RGB")


def _soften(noise):
    """Cheap 3×3 blur so the grain looks like film, not single-pixel static."""

    import numpy as np

    padded = np.pad(noise, 1, mode="edge")
    return (
        padded[:-2, :-2]
        + padded[:-2, 1:-1]
        + padded[:-2, 2:]
        + padded[1:-1, :-2]
        + padded[1:-1, 1:-1]
        + padded[1:-1, 2:]
        + padded[2:, :-2]
        + padded[2:, 1:-1]
        + padded[2:, 2:]
    ) / 9.0
