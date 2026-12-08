"""Print size, models, and the limits the rest of the app shares.

Displate's tall print file used here is 2900×4060. That ratio is exactly 5:7
(2900 × 7 = 4060 × 5). The wide file is the same picture turned on its side.
"""

from __future__ import annotations

from dataclasses import dataclass

PORTRAIT_SIZE = (2900, 4060)
LANDSCAPE_SIZE = (4060, 2900)

# A cropped picture within 2% of the print size is already large enough.
# Enlarging it by a fraction of a percent with the AI model would be slower
# and no sharper, so the AI step is skipped.
ALREADY_ENOUGH = 1.02

# Past this, the upscale is called out in the window. Displate can reject it.
HEAVY_ENLARGEMENT = 2.0

# The bundled photo and anime models only enlarge 4×. Anything beyond that
# is an ordinary resize after the AI step.
MODEL_SCALE_LIMIT = 4

# Refuse an AI pass whose long side would be larger than this. The temporary
# image would use more memory than this tool should ask for.
MAX_UPSCALED_SIDE = 20000

TARGET_DPI = 300


@dataclass(frozen=True)
class ModelInfo:
    id: str
    label: str
    description: str
    # "x4" models are fixed at 4×. "animevideo" has separate 2×, 3×, and 4× files.
    kind: str


MODELS: tuple[ModelInfo, ...] = (
    ModelInfo(
        id="realesrgan-x4plus",
        label="Photos and paintings",
        description=(
            "Best general choice for AI art, photos, and painterly pictures. "
            "Enlarges 4×, then the app fits the exact print size."
        ),
        kind="x4",
    ),
    ModelInfo(
        id="realesrgan-x4plus-anime",
        label="Anime and flat art",
        description=(
            "Better for anime, cartoons, and hard-edged flat color. "
            "Enlarges 4×, then the app fits the exact print size."
        ),
        kind="x4",
    ),
    ModelInfo(
        id="realesr-animevideov3",
        label="Faster anime",
        description=(
            "A smaller anime model. Uses 2×, 3×, or 4×, whichever covers the picture. "
            "Not meant for photos or painterly art."
        ),
        kind="animevideo",
    ),
)

DEFAULT_MODEL = MODELS[0].id

# The 2022 Windows build ships these two as the full-size models. The install
# is not considered complete until both pairs are present.
REQUIRED_MODELS = ("realesrgan-x4plus", "realesrgan-x4plus-anime")

TILE_CHOICES: tuple[tuple[str, int], ...] = (
    ("Normal (good for an 8 GB card)", 256),
    ("Lower memory", 128),
    ("Faster, uses more memory", 512),
    ("Automatic", 0),
)
DEFAULT_TILE = 256


def model_by_id(model_id: str) -> ModelInfo:
    for model in MODELS:
        if model.id == model_id:
            return model
    known = ", ".join(model.id for model in MODELS)
    raise KeyError(f"Unknown model {model_id!r}. Expected one of: {known}.")


def model_label(model_id: str) -> str:
    try:
        return model_by_id(model_id).label
    except KeyError:
        return model_id
