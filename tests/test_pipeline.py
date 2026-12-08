import struct
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageCms, ImageOps
from PIL.PngImagePlugin import PngInfo

from displate_upscaler.batch import process_batch
from displate_upscaler.constants import LANDSCAPE_SIZE, PORTRAIT_SIZE
from displate_upscaler.errors import UpscaleError
from displate_upscaler.grain import apply_film_grain
from displate_upscaler.pipeline import (
    JobOptions,
    Plan,
    plan_job,
    prepare_image,
    process_image,
    read_display_size,
    render,
    save_print_png,
)
from displate_upscaler.upscalers import LanczosUpscaler


class Boom:
    def upscale(self, *args, **kwargs):
        raise AssertionError("the AI upscaler should not have been called")


def test_print_ratio_is_exactly_five_to_seven():
    assert PORTRAIT_SIZE == (2900, 4060)
    assert LANDSCAPE_SIZE == (4060, 2900)
    assert 2900 * 7 == 4060 * 5


def test_plans_for_the_sizes_an_artist_actually_has():
    wide = plan_job(1280, 720, JobOptions())
    assert wide.target_size == (4060, 2900)
    assert wide.ai_scale == 4
    assert wide.scale_needed == pytest.approx(4060 / 1008)
    assert any("Displate" in warning for warning in wide.warnings)

    tall = plan_job(720, 1280, JobOptions())
    assert tall.target_size == (2900, 4060)
    assert tall.ai_scale == 4

    # A 3072×4096 portrait file is already enough pixels after the 5:7 cut.
    large = plan_job(3072, 4096, JobOptions())
    assert large.target_size == (2900, 4060)
    assert large.ai_scale is None
    assert large.scale_needed < 1.02
    assert large.warnings == ()

    exact = plan_job(2000, 2800, JobOptions())
    assert exact.crop_box == (0, 0, 2000, 2800)
    assert exact.ai_scale == 4
    assert exact.scale_needed == pytest.approx(1.45)
    assert exact.warnings == ()

    square = plan_job(1000, 1000, JobOptions())
    assert square.orientation == "portrait"
    assert square.target_size == (2900, 4060)
    assert any("Displate" in warning for warning in square.warnings)

    forced = plan_job(720, 1280, JobOptions(orientation="landscape"))
    assert forced.target_size == (4060, 2900)


def test_anime_model_picks_the_smallest_scale_that_covers():
    options = JobOptions(model="realesr-animevideov3")
    assert plan_job(2000, 2800, options).ai_scale == 2
    assert plan_job(1000, 1400, options).ai_scale == 3
    assert plan_job(800, 1120, options).ai_scale == 4
    assert plan_job(2900, 4060, options).ai_scale is None


def test_crop_position_keeps_the_requested_side_and_does_not_stretch():
    center = plan_job(400, 200, JobOptions(orientation="landscape"))
    assert center.crop_box == (60, 0, 340, 200)
    left = plan_job(400, 200, JobOptions(orientation="landscape", h_pos=0))
    assert left.crop_box == (0, 0, 280, 200)
    right = plan_job(400, 200, JobOptions(orientation="landscape", h_pos=100))
    assert right.crop_box == (120, 0, 400, 200)

    top = plan_job(200, 400, JobOptions(orientation="portrait", v_pos=0))
    assert top.crop_box == (0, 0, 200, 280)
    bottom = plan_job(200, 400, JobOptions(orientation="portrait", v_pos=100))
    assert bottom.crop_box == (0, 120, 200, 400)

    image = Image.new("RGB", (400, 200), "white")
    image.paste((255, 0, 0), (0, 0, 50, 200))
    image.paste((0, 0, 255), (350, 0, 400, 200))
    image.paste((0, 255, 0), (150, 40, 250, 160))

    center_crop = image.crop(center.crop_box)
    assert center_crop.getpixel((0, 0)) == (255, 255, 255)
    assert center_crop.getpixel((center_crop.size[0] - 1, 0)) == (255, 255, 255)
    assert center_crop.getpixel((100, 80)) == (0, 255, 0)
    assert image.crop(left.crop_box).getpixel((0, 0)) == (255, 0, 0)
    assert image.crop(right.crop_box).getpixel((right.crop_box[2] - right.crop_box[0] - 1, 0)) == (0, 0, 255)

    crop_w, crop_h = center.crop_size
    target_w, target_h = center.target_size
    assert abs((crop_w / crop_h) - (target_w / target_h)) < 0.001


def test_wide_1280x720_becomes_exact_landscape_png(tmp_path: Path):
    source = tmp_path / "wide.png"
    Image.new("RGB", (1280, 720), (30, 60, 90)).save(source)
    before = source.read_bytes()
    destination, plan = process_image(source, JobOptions(), upscaler=LanczosUpscaler())
    assert plan.target_size == (4060, 2900)
    assert plan.ai_scale == 4
    assert destination.name == "wide-4060x2900-300dpi.png"
    assert source.read_bytes() == before
    _assert_print_file(destination, (4060, 2900))


def test_tall_720x1280_becomes_exact_portrait_png_without_metadata(tmp_path: Path):
    source = tmp_path / "tall.png"
    image = Image.new("RGB", (720, 1280), (80, 20, 20))
    note = PngInfo()
    note.add_text("Comment", "sample comment")
    image.save(source, pnginfo=note, dpi=(72, 72))
    destination, plan = process_image(
        source,
        JobOptions(grain_enabled=True, grain_strength=15),
        upscaler=LanczosUpscaler(),
    )
    assert plan.target_size == (2900, 4060)
    assert destination.name == "tall-2900x4060-300dpi.png"
    _assert_print_file(destination, (2900, 4060))
    kinds = {kind for kind, _payload in _png_chunks(destination)}
    assert b"tEXt" not in kinds
    assert b"eXIf" not in kinds


def test_exact_print_size_skips_ai_and_keeps_pixels(tmp_path: Path):
    source = tmp_path / "ready.png"
    image = Image.new("RGB", (2900, 4060), (10, 20, 30))
    image.putpixel((0, 0), (255, 0, 0))
    image.putpixel((2899, 4059), (0, 255, 0))
    image.save(source)
    destination, plan = process_image(source, JobOptions(), upscaler=Boom())
    assert plan.ai_scale is None
    assert plan.warnings == ()
    with Image.open(destination) as saved:
        assert saved.size == (2900, 4060)
        assert saved.getpixel((0, 0)) == (255, 0, 0)
        assert saved.getpixel((2899, 4059)) == (0, 255, 0)
    _assert_print_file(destination, (2900, 4060))


def test_skip_ai_still_hits_the_exact_size_and_does_not_call_the_upscaler(tmp_path: Path):
    source = tmp_path / "tiny.png"
    Image.new("RGB", (64, 64), "white").save(source)
    destination, plan = process_image(source, JobOptions(skip_ai=True), upscaler=Boom())
    assert plan.ai_scale is None
    assert plan.warnings
    _assert_print_file(destination, (2900, 4060))


def test_batch_writes_both_orientations(tmp_path: Path):
    wide = tmp_path / "wide.png"
    tall = tmp_path / "tall.png"
    Image.new("RGB", (320, 180), "white").save(wide)
    Image.new("RGB", (180, 320), "white").save(tall)
    results = process_batch(
        [wide, tall],
        JobOptions(skip_ai=True),
        upscaler=Boom(),
        output_dir=tmp_path / "prints",
    )
    assert [item.error for item in results] == [None, None]
    with Image.open(results[0].output) as wide_print:
        assert wide_print.size == (4060, 2900)
    with Image.open(results[1].output) as tall_print:
        assert tall_print.size == (2900, 4060)


def test_exif_orientation_is_applied_before_choosing_tall_or_wide(tmp_path: Path):
    image = Image.new("RGB", (200, 100), (0, 0, 200))
    exif = image.getexif()
    exif[274] = 6
    path = tmp_path / "sideways.jpg"
    image.save(path, "JPEG", exif=exif.tobytes(), quality=95)
    assert read_display_size(path) == (100, 200)
    prepared = prepare_image(path)
    assert prepared.size == (100, 200)
    with Image.open(path) as stored:
        assert ImageOps.exif_transpose(stored).size == (100, 200)
    plan = plan_job(prepared.size[0], prepared.size[1], JobOptions())
    assert plan.target_size == (2900, 4060)


def test_transparency_is_flattened_onto_white(tmp_path: Path):
    image = Image.new("RGBA", (50, 80), (255, 0, 0, 0))
    image.putpixel((5, 5), (0, 0, 255, 255))
    path = tmp_path / "glass.png"
    image.save(path)
    prepared = prepare_image(path)
    assert prepared.mode == "RGB"
    assert prepared.getpixel((0, 0)) == (255, 255, 255)
    assert prepared.getpixel((5, 5)) == (0, 0, 255)


def test_huge_upscale_is_refused_before_it_runs():
    image = Image.new("RGB", (6000, 80), "white")
    plan = Plan(
        orientation="landscape",
        target_size=(4060, 2900),
        crop_box=(0, 0, 6000, 80),
        scale_needed=40,
        ai_scale=4,
        warnings=(),
        notes=(),
    )
    with pytest.raises(UpscaleError, match="memory"):
        render(image, plan, JobOptions(), Boom())


def test_grain_is_off_at_zero_and_light_when_asked():
    image = Image.new("RGB", (90, 90), (128, 128, 128))
    assert apply_film_grain(image, 0, seed=1).tobytes() == image.tobytes()
    once = apply_film_grain(image, 15, seed=3)
    twice = apply_film_grain(image, 15, seed=3)
    assert once.size == image.size
    assert once.tobytes() == twice.tobytes()
    assert once.tobytes() != image.tobytes()
    assert image.tobytes() == Image.new("RGB", (90, 90), (128, 128, 128)).tobytes()
    delta = np.abs(np.asarray(once, dtype=np.int16) - np.asarray(image, dtype=np.int16)).mean()
    assert 0.3 < delta < 6


def test_save_print_png_strips_text_and_embeds_300_dpi(tmp_path: Path):
    source = Image.new("RGB", (40, 30), (12, 34, 56))
    path = tmp_path / "plain.png"
    save_print_png(source, path)
    _assert_print_file(path, (40, 30))


def _assert_print_file(path: Path, size: tuple[int, int]) -> None:
    with Image.open(path) as image:
        assert image.format == "PNG"
        assert image.mode == "RGB"
        assert image.size == size
        dpi = image.info["dpi"]
        assert abs(dpi[0] - 300) < 0.5
        assert abs(dpi[1] - 300) < 0.5
        profile = image.info.get("icc_profile")
        assert profile and profile[12:16] == b"mntr" and profile[16:20] == b"RGB "
        description = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(BytesIO(profile)))
        assert "sRGB" in str(description)
    chunks = _png_chunks(path)
    kinds = {kind for kind, _payload in chunks}
    assert not (kinds & {b"tEXt", b"zTXt", b"iTXt", b"eXIf"})
    assert b"iCCP" in kinds
    phys = dict(chunks)[b"pHYs"]
    x_ppm, y_ppm, unit = struct.unpack(">IIB", phys)
    assert unit == 1
    expected = round(300 / 0.0254)
    assert abs(x_ppm - expected) <= 2
    assert abs(y_ppm - expected) <= 2
    width, height, bit_depth, color_type = struct.unpack(">IIBB", dict(chunks)[b"IHDR"][:10])
    assert (width, height) == size
    assert bit_depth == 8
    assert color_type == 2


def _png_chunks(path: Path) -> list[tuple[bytes, bytes]]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    position = 8
    chunks = []
    while position + 12 <= len(data):
        length = int.from_bytes(data[position : position + 4], "big")
        kind = data[position + 4 : position + 8]
        payload = data[position + 8 : position + 8 + length]
        chunks.append((kind, payload))
        position += 12 + length
        if kind == b"IEND":
            break
    return chunks
