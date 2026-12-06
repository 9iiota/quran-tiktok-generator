"""Parsing and formatting of timestamps such as ``1:04.485`` or ``1:02:03.250``."""

from __future__ import annotations


def parse(value: str | float | int) -> float:
    """Parse ``[[H:]M:]S[.fff]`` (or a plain number) into seconds.

    Unlike the original implementation this accepts hours, so recitations
    longer than an hour (e.g. a full Al-A'raf) work.
    """
    if isinstance(value, (int, float)):
        return float(value)

    text = value.strip()
    if not text:
        raise ValueError("empty timestamp")

    parts = text.split(":")
    if len(parts) > 3:
        raise ValueError(f"invalid timestamp: {value!r}")

    seconds = 0.0
    for part in parts:
        seconds = seconds * 60 + float(part)
    return round(seconds, 3)


def format(seconds: float) -> str:  # noqa: A001 - mirrors parse()
    """Format seconds as ``M:SS.fff`` (or ``H:MM:SS.fff`` past an hour)."""
    millis = int(round(max(seconds, 0.0) * 1000))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}.{millis:03d}"
    return f"{minutes}:{secs:02d}.{millis:03d}"
