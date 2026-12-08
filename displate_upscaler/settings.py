"""Saved choices. The picture list is not saved; the print settings are."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from displate_upscaler.constants import DEFAULT_MODEL, DEFAULT_TILE, TILE_CHOICES, model_by_id
from displate_upscaler.errors import UpscaleError
from displate_upscaler.paths import config_dir, default_engine_dir


@dataclass
class Settings:
    engine_dir: str = ""
    output_mode: str = "beside"  # beside | folder
    output_dir: str = ""
    model: str = DEFAULT_MODEL
    orientation: str = "auto"  # auto | portrait | landscape
    h_pos: float = 50.0
    v_pos: float = 50.0
    skip_ai: bool = False
    grain: bool = False
    grain_strength: float = 15.0
    tile_size: int = DEFAULT_TILE
    gpu: str = ""
    last_open_dir: str = ""
    scale_choice: str = "auto"

    def resolved_engine_dir(self) -> Path:
        text = self.engine_dir.strip()
        if text:
            return Path(text).expanduser()
        return default_engine_dir()

    def resolved_output_dir(self) -> Path | None:
        if self.output_mode != "folder":
            return None
        text = self.output_dir.strip()
        if not text:
            return None
        return Path(text).expanduser()


def settings_path() -> Path:
    return config_dir() / "settings.json"


def load_settings() -> Settings:
    path = settings_path()
    if not path.is_file():
        return Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    return Settings(
        engine_dir=_text(data.get("engine_dir")),
        output_mode=_choice(data.get("output_mode"), {"beside", "folder"}, "beside"),
        output_dir=_text(data.get("output_dir")),
        model=_model(data.get("model")),
        orientation=_choice(data.get("orientation"), {"auto", "portrait", "landscape"}, "auto"),
        h_pos=_unit(data.get("h_pos"), 50.0),
        v_pos=_unit(data.get("v_pos"), 50.0),
        skip_ai=_bool(data.get("skip_ai")),
        grain=_bool(data.get("grain")),
        grain_strength=_unit(data.get("grain_strength"), 15.0),
        tile_size=_tile(data.get("tile_size")),
        gpu=_text(data.get("gpu")),
        last_open_dir=_text(data.get("last_open_dir")),
        scale_choice=_choice(data.get("scale_choice"), {"auto", "2", "3", "4"}, "auto"),
    )


def save_settings(settings: Settings) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
    temp.replace(path)


def parse_gpu(value: str) -> int | None:
    text = str(value).strip().lower()
    if text in ("", "auto", "automatic"):
        return None
    try:
        number = int(text)
    except ValueError as exc:
        raise UpscaleError(
            "Graphics card number must be a whole number, or left blank for automatic."
        ) from exc
    if number < 0:
        raise UpscaleError("Graphics card number cannot be negative.")
    return number


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _bool(value: object) -> bool:
    return bool(value) if isinstance(value, bool) else False


def _choice(value: object, allowed: set[str], default: str) -> str:
    if isinstance(value, str) and value in allowed:
        return value
    return default


def _model(value: object) -> str:
    if isinstance(value, str):
        try:
            model_by_id(value)
        except KeyError:
            return DEFAULT_MODEL
        return value
    return DEFAULT_MODEL


def _tile(value: object) -> int:
    allowed = {tile for _, tile in TILE_CHOICES}
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return DEFAULT_TILE
    return number if number in allowed else DEFAULT_TILE


def _unit(value: object, default: float) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return min(100.0, max(0.0, number))
