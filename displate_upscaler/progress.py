"""Time left, and any percent lines the upscaler prints."""

from __future__ import annotations

import re

_PERCENT = re.compile(r"(?<!\d)(\d{1,3}(?:\.\d+)?)\s*%")


def fraction_from_tool_line(text: str) -> float | None:
    """Return 0–1 if a line from the upscaler looks like progress."""

    match = _PERCENT.search(text)
    if not match:
        return None
    value = float(match.group(1))
    if value < 0 or value > 100:
        return None
    return value / 100.0


def estimate_remaining(
    completed_seconds: list[float],
    current_elapsed: float,
    current_fraction: float | None,
    files_after_this: int,
) -> float | None:
    """Seconds still to go. None until there is enough information to guess."""

    if current_fraction is not None and current_fraction >= 0.05:
        current_total = current_elapsed / current_fraction
        current_left = max(0.0, current_total - current_elapsed)
        typical = current_total
        if completed_seconds:
            typical = sum(completed_seconds) / len(completed_seconds)
        return current_left + typical * files_after_this
    if not completed_seconds:
        return None
    typical = sum(completed_seconds) / len(completed_seconds)
    current_left = max(0.0, typical - current_elapsed)
    return current_left + typical * files_after_this


def format_eta(seconds: float | None) -> str:
    if seconds is None:
        return "Estimating time…"
    if seconds < 8:
        return "Almost done"
    total = int(seconds + 0.5)
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"About {hours} h {minutes} min left"
    if minutes:
        return f"About {minutes} min {secs} s left"
    return f"About {secs} s left"
