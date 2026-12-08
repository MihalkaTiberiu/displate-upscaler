"""Where the app, the engine, and the settings live."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def bundle_dir() -> Path:
    """Folder that holds bundled files such as the icon.

    A packaged exe unpacks those files into a temporary folder. A source
    checkout keeps them in the project folder.
    """

    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def asset_path(name: str) -> Path:
    return bundle_dir() / "assets" / name


def application_dir() -> Path:
    """Folder the person launched.

    For the packaged exe this is the folder that contains DisplateUpscaler.exe,
    so the engine download sits next to the exe (put that folder on D:).
    For a source checkout it is the project folder.
    """

    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def default_engine_dir() -> Path:
    return application_dir() / "engine"


def config_dir() -> Path:
    override = os.environ.get("DISPLATE_UPSCALER_CONFIG_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    return base / "DisplateUpscaler"
