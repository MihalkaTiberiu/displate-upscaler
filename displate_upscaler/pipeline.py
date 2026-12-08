"""Turn one picture into an exact Displate print file.

The order is deliberate:

1. Honor the camera orientation, then throw the rest of the metadata away.
2. Cut to the 5:7 print shape. The cut is centered unless the person slides it.
   The picture is never stretched.
3. If the cut is smaller than the print, enlarge it with the graphics card.
   The photo and anime models only do 4×, so a smaller enlargement is a 4×
   pass followed by a shrink. That is sharper than stretching.
4. Fit the exact pixel size with Lanczos. No sharpening is applied.
5. Optionally add a very light grain, then save a fresh sRGB PNG at 300 DPI.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

from displate_upscaler.constants import (
    ALREADY_ENOUGH,
    HEAVY_ENLARGEMENT,
    LANDSCAPE_SIZE,
    MAX_UPSCALED_SIDE,
    MODEL_SCALE_LIMIT,
    PORTRAIT_SIZE,
    TARGET_DPI,
    model_by_id,
)
from displate_upscaler.errors import Cancelled, UpscaleError
from displate_upscaler.files import output_path_for
from displate_upscaler.grain import apply_film_grain

_SRGB_BYTES: bytes | None = None


@dataclass
class JobOptions:
    model: str = "realesrgan-x4plus"
    orientation: str = "auto"
    h_pos: float = 50.0
    v_pos: float = 50.0
    skip_ai: bool = False
    grain_enabled: bool = False
    grain_strength: float = 15.0
    tile_size: int = 256
    gpu_id: int | None = None
    scale_choice: str = "auto"  # auto, 2, 3, or 4


@dataclass(frozen=True)
class Plan:
    orientation: str
    target_size: tuple[int, int]
    crop_box: tuple[int, int, int, int]
    scale_needed: float
    ai_scale: int | None
    warnings: tuple[str, ...]
    notes: tuple[str, ...]

    @property
    def crop_size(self) -> tuple[int, int]:
        left, top, right, bottom = self.crop_box
        return (right - left, bottom - top)

    def short_label(self) -> str:
        width, height = self.target_size
        shape = "Tall" if self.orientation == "portrait" else "Wide"
        if self.ai_scale is None:
            return f"{shape} {width}×{height}, resize only"
        return f"{shape} {width}×{height}, about {self.scale_needed:.1f}×"

    def summary(self) -> str:
        width, height = self.target_size
        crop_w, crop_h = self.crop_size
        shape = "Tall" if self.orientation == "portrait" else "Wide"
        if self.ai_scale:
            steps = (
                f"Cut to {crop_w}×{crop_h}, upscale {self.ai_scale}× on the graphics card, "
                f"then fit to exactly {width}×{height}."
            )
        elif (crop_w, crop_h) == (width, height):
            steps = f"Already {width}×{height}. It will be saved as the print file."
        else:
            steps = f"Cut to {crop_w}×{crop_h}, then resize to exactly {width}×{height}. No AI upscale."
        if self.scale_needed > ALREADY_ENOUGH:
            extra = f" Needs about {self.scale_needed:.1f}× enlargement."
        elif self.scale_needed < 0.98:
            extra = " Shrinking to the print size."
        else:
            extra = ""
        return f"{shape} print, {width}×{height}. {steps}{extra}"


def choose_target(orientation: str, src_w: int, src_h: int) -> tuple[str, tuple[int, int]]:
    if orientation == "portrait":
        return "portrait", PORTRAIT_SIZE
    if orientation == "landscape":
        return "landscape", LANDSCAPE_SIZE
    if src_w > src_h:
        return "landscape", LANDSCAPE_SIZE
    # Square pictures become the tall print. Displate's usual format is tall.
    return "portrait", PORTRAIT_SIZE


def crop_box(
    src_w: int,
    src_h: int,
    target_w: int,
    target_h: int,
    h_pos: float,
    v_pos: float,
) -> tuple[int, int, int, int]:
    """Largest cut with the print's shape. 0 is the left or top, 100 the other edge."""

    if src_w < 1 or src_h < 1:
        raise UpscaleError("This picture is too small to make a print file.")
    # Wider than the target: the limit is the height, and the sides are cut.
    if src_w * target_h > src_h * target_w:
        crop_h = src_h
        crop_w = int(round(src_h * target_w / target_h))
    else:
        crop_w = src_w
        crop_h = int(round(src_w * target_h / target_w))
    crop_w = min(src_w, max(1, crop_w))
    crop_h = min(src_h, max(1, crop_h))
    x = int(round((src_w - crop_w) * (_clamp_pos(h_pos) / 100.0)))
    y = int(round((src_h - crop_h) * (_clamp_pos(v_pos) / 100.0)))
    x = min(max(0, x), src_w - crop_w)
    y = min(max(0, y), src_h - crop_h)
    return (x, y, x + crop_w, y + crop_h)


def choose_ai_scale(
    model: str,
    scale_needed: float,
    skip_ai: bool,
    scale_choice: str = "auto",
) -> int | None:
    if skip_ai or scale_needed <= ALREADY_ENOUGH:
        return None
    info = model_by_id(model)
    if scale_choice in {"2", "3", "4"} and info.kind == "animevideo":
        return int(scale_choice)
    if info.kind == "animevideo":
        if scale_needed <= 2:
            return 2
        if scale_needed <= 3:
            return 3
        return 4
    return 4


def plan_job(src_w: int, src_h: int, options: JobOptions) -> Plan:
    if src_w < 2 or src_h < 2:
        raise UpscaleError("This picture is too small to make a print file.")
    try:
        model_by_id(options.model)
    except KeyError as exc:
        raise UpscaleError(str(exc)) from exc
    orientation, target = choose_target(options.orientation, src_w, src_h)
    box = crop_box(src_w, src_h, target[0], target[1], options.h_pos, options.v_pos)
    crop_w = box[2] - box[0]
    crop_h = box[3] - box[1]
    scale_needed = max(target[0] / crop_w, target[1] / crop_h)
    ai_scale = choose_ai_scale(
        options.model,
        scale_needed,
        options.skip_ai,
        getattr(options, "scale_choice", "auto"),
    )
    warnings, notes = _messages(scale_needed, ai_scale, options.skip_ai)
    return Plan(
        orientation=orientation,
        target_size=target,
        crop_box=box,
        scale_needed=scale_needed,
        ai_scale=ai_scale,
        warnings=warnings,
        notes=notes,
    )


def prepare_image(path: Path) -> Image.Image:
    """Open a picture as RGB, upright, with transparency flattened onto white."""

    try:
        with Image.open(path) as opened:
            icc = opened.info.get("icc_profile")
            image = ImageOps.exif_transpose(opened)
            if icc is None:
                icc = image.info.get("icc_profile")
            if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
                rgba = image.convert("RGBA")
                background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                prepared = Image.alpha_composite(background, rgba).convert("RGB")
            elif image.mode != "RGB":
                prepared = image.convert("RGB")
            else:
                prepared = image.copy()
    except UpscaleError:
        raise
    except Exception as exc:
        raise UpscaleError(
            f"Could not open {path.name}. Save it as a PNG or JPG and try again."
        ) from exc
    if icc and isinstance(icc, bytes):
        prepared = _convert_to_srgb(prepared, icc)
    return prepared


def read_display_size(path: Path) -> tuple[int, int]:
    """Width and height after the camera orientation is applied, without a full decode."""

    try:
        with Image.open(path) as image:
            width, height = image.size
            try:
                orientation = int(image.getexif().get(274, 1) or 1)
            except Exception:
                orientation = 1
    except Exception as exc:
        raise UpscaleError(
            f"Could not open {path.name}. Save it as a PNG or JPG and try again."
        ) from exc
    if orientation in (5, 6, 7, 8):
        return height, width
    return width, height


def render(
    image: Image.Image,
    plan: Plan,
    options: JobOptions,
    upscaler,
    on_progress=None,
    on_log=None,
    cancel=None,
) -> Image.Image:
    cropped = image.crop(plan.crop_box)
    if plan.ai_scale:
        if upscaler is None:
            raise UpscaleError(
                "The graphics-card upscaler is not set up, so this picture was not saved."
            )
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        long_side = max(cropped.size) * plan.ai_scale
        if long_side > MAX_UPSCALED_SIDE:
            raise UpscaleError(
                "This picture is very large, and upscaling it would use too much memory. "
                "Turn on “Skip AI upscale”, or start from a smaller file."
            )
        if on_progress is not None:
            on_progress(None, "Upscaling on the graphics card… this can take a few minutes.")
        upscaled = upscaler.upscale(
            cropped,
            scale=plan.ai_scale,
            model=options.model,
            tile_size=options.tile_size,
            gpu_id=options.gpu_id,
            on_progress=on_progress,
            on_log=on_log,
            cancel=cancel,
        )
        expected = (cropped.size[0] * plan.ai_scale, cropped.size[1] * plan.ai_scale)
        if upscaled.size != expected:
            raise UpscaleError(
                f"The upscaler returned {upscaled.size[0]}×{upscaled.size[1]}, "
                f"but {expected[0]}×{expected[1]} was expected. The print file was not saved."
            )
        if on_progress is not None:
            on_progress(0.85, "Fitting the exact print size…")
        fitted = _fit(upscaled, plan.target_size)
    else:
        if on_progress is not None:
            on_progress(0.4, "Resizing to the exact print size…")
        fitted = _fit(cropped, plan.target_size)
    if fitted.mode != "RGB":
        fitted = fitted.convert("RGB")
    if options.grain_enabled and options.grain_strength > 0:
        if on_progress is not None:
            on_progress(0.9, "Adding a light grain…")
        fitted = apply_film_grain(fitted, options.grain_strength)
    if fitted.size != plan.target_size:
        raise UpscaleError("The print file did not come out at the exact size, so it was not saved.")
    return fitted


def process_image(
    source: Path,
    options: JobOptions,
    upscaler=None,
    output_dir: Path | None = None,
    on_progress=None,
    on_log=None,
    cancel=None,
) -> tuple[Path, Plan]:
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    if on_progress is not None:
        on_progress(0.05, "Opening picture…")
    image = prepare_image(source)
    plan = plan_job(image.size[0], image.size[1], options)
    if on_log is not None:
        on_log(plan.summary(), "info")
        for note in plan.notes:
            on_log(note, "info")
        for warning in plan.warnings:
            on_log(warning, "warn")
    result = render(
        image,
        plan,
        options,
        upscaler,
        on_progress=on_progress,
        on_log=on_log,
        cancel=cancel,
    )
    destination = output_path_for(source, plan.target_size, output_dir)
    if on_progress is not None:
        on_progress(0.94, "Saving PNG…")
    save_print_png(result, destination)
    if on_log is not None:
        on_log(f"Saved {destination}", "ok")
    if on_progress is not None:
        on_progress(1.0, "Saved.")
    return destination, plan


def save_print_png(image: Image.Image, path: Path) -> None:
    """Write a new PNG: sRGB, 300 DPI, and none of the source metadata."""

    path.parent.mkdir(parents=True, exist_ok=True)
    # A brand-new image so EXIF, text chunks, and the old color profile cannot ride along.
    clean = Image.new("RGB", image.size)
    clean.paste(image.convert("RGB"))
    clean.save(
        path,
        format="PNG",
        dpi=(TARGET_DPI, TARGET_DPI),
        icc_profile=srgb_profile_bytes(),
        compress_level=6,
    )


def srgb_profile_bytes() -> bytes:
    global _SRGB_BYTES
    if _SRGB_BYTES is None:
        profile = ImageCms.createProfile("sRGB")
        if isinstance(profile, bytes):
            blob = profile
        elif hasattr(profile, "tobytes"):
            blob = profile.tobytes()
        else:
            blob = ImageCms.ImageCmsProfile(profile).tobytes()
        if not blob or len(blob) < 32:
            raise UpscaleError("Could not prepare an sRGB color profile.")
        _SRGB_BYTES = blob
    return _SRGB_BYTES


def _fit(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    if image.size == size:
        return image
    return image.resize(size, Image.Resampling.LANCZOS)


def _clamp_pos(value: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 50.0
    if number != number:
        return 50.0
    return min(100.0, max(0.0, number))


def _convert_to_srgb(image: Image.Image, icc: bytes) -> Image.Image:
    try:
        source = ImageCms.ImageCmsProfile(BytesIO(icc))
        destination = ImageCms.createProfile("sRGB")
        converted = ImageCms.profileToProfile(image, source, destination, outputMode="RGB")
    except Exception:
        return image
    if converted is None:
        return image
    return converted.convert("RGB")


def _messages(
    scale_needed: float,
    ai_scale: int | None,
    skip_ai: bool,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    warnings: list[str] = []
    notes: list[str] = []
    if scale_needed > MODEL_SCALE_LIMIT + 0.05 and ai_scale is not None:
        warnings.append(
            f"This picture has to be enlarged about {scale_needed:.1f} times. "
            f"The AI model only goes to {ai_scale}×, so the rest is an ordinary resize and will look soft. "
            "Displate's review can reject this. Generating the artwork larger is the safer route."
        )
    elif scale_needed > HEAVY_ENLARGEMENT:
        warnings.append(
            f"This picture has to be enlarged about {scale_needed:.1f} times. "
            "That is a heavy upscale, and Displate's review can reject it. "
            "If you can, generate the artwork larger (a tall 5:7 picture, around 4K or bigger) "
            "and run it through this app with AI upscale turned off."
        )
    elif skip_ai and scale_needed > ALREADY_ENOUGH:
        warnings.append(
            f"AI upscale is turned off, so this picture will be enlarged about {scale_needed:.1f} times "
            "with an ordinary resize. It will look softer than the graphics-card upscaler."
        )
    if ai_scale is None and scale_needed <= ALREADY_ENOUGH:
        if skip_ai:
            notes.append("AI upscale is off. The picture will only be cropped and resized.")
        else:
            notes.append(
                "This picture is already large enough. It will be cropped and resized, "
                "and the AI upscaler will not be used."
            )
    return tuple(warnings), tuple(notes)
