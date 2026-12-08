"""Stand-in enlarger for tests.

The real app always uses the graphics-card upscaler in engine.py.
This class only exists so the crop, the exact print size, and the PNG
file can be tested on a machine that has no Vulkan device.
"""

from __future__ import annotations

from PIL import Image

from displate_upscaler.errors import Cancelled


class LanczosUpscaler:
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
        cancel=None,
    ) -> Image.Image:
        del model, tile_size, gpu_id, on_log
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        if on_progress is not None:
            on_progress(0.5, "Resizing…")
        width, height = image.size
        return image.resize((width * int(scale), height * int(scale)), Image.Resampling.LANCZOS)
