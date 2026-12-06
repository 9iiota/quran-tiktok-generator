"""Turning a recitation + video spec into exact timings. Pure logic, no video."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .config import Timing
from .library import Line, VideoSpec
from .markers import Boundary


class TimelineError(ValueError):
    pass


@dataclass(frozen=True)
class Segment:
    """One line of text on screen. Times are relative to the video start."""

    line: Line
    start: float
    end: float
    text_end: float

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def text_duration(self) -> float:
        return self.text_end - self.start


@dataclass(frozen=True)
class Timeline:
    audio_start: float  # where the video starts in the audio file
    audio_end: float
    segments: list[Segment]

    @property
    def duration(self) -> float:
        return self.audio_end - self.audio_start


def check_alignment(lines: list[Line], boundaries: list[Boundary]) -> Optional[str]:
    """Describe a mismatch between the number of lines and markers, if any.

    Fewer markers than lines is allowed (only the first lines are timed, and
    only videos within them can be made); more markers than lines is not.
    """
    expected = len(lines) + 1
    if len(boundaries) in (expected, len(lines)):
        return None
    if len(boundaries) < len(lines):
        return (f"only {len(boundaries)} markers for {len(lines)} lines: lines "
                f"{len(boundaries)}-{len(lines)} have no timing yet")
    return (
        f"{len(boundaries)} markers for {len(lines)} lines in chapter.csv "
        f"(expected {expected}: one per line plus one at the end)"
    )


def line_range(lines: list[Line], spec: VideoSpec) -> tuple[int, int]:
    """Indexes (0-based, inclusive) of the first and last line of the video."""
    if spec.start_line is not None:
        if not 1 <= spec.start_line <= len(lines):
            raise TimelineError(f"start_line {spec.start_line} is outside 1-{len(lines)}")
        first = spec.start_line - 1
    else:
        first = _verse_start(lines, spec.first_verse)

    if spec.end_line is not None:
        if not 1 <= spec.end_line <= len(lines):
            raise TimelineError(f"end_line {spec.end_line} is outside 1-{len(lines)}")
        last = spec.end_line - 1
    else:
        last = _verse_start(lines, spec.last_verse)
        while last + 1 < len(lines) and not lines[last + 1].starts_verse:
            last += 1

    if last < first:
        raise TimelineError(f"The video would end (line {last + 1}) before it starts (line {first + 1})")
    return first, last


def _verse_start(lines: list[Line], verse: int) -> int:
    for index, line in enumerate(lines):
        if line.starts_verse and line.verse == verse:
            return index
    available = sorted({l.verse for l in lines if l.starts_verse})
    raise TimelineError(
        f"Verse {verse} has no line in chapter.csv (available: {_ranges(available)})"
    )


def _ranges(numbers: list[int]) -> str:
    if not numbers:
        return "none"
    parts, start, prev = [], numbers[0], numbers[0]
    for n in numbers[1:] + [None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        parts.append(str(start) if start == prev else f"{start}-{prev}")
        if n is not None:
            start = prev = n
    return ", ".join(parts)


def build_timeline(
    lines: list[Line],
    boundaries: list[Boundary],
    spec: VideoSpec,
    timing: Timing,
    audio_duration: Optional[float] = None,
) -> Timeline:
    boundaries = list(boundaries)
    if len(boundaries) == len(lines):
        if audio_duration is None:
            raise TimelineError("No end marker and the audio length is unknown")
        boundaries.append(Boundary(audio_duration))

    first, last = line_range(lines, spec)
    if last + 1 >= len(boundaries):
        raise TimelineError(
            f"Line {lines[last].number} has no end: Markers.csv has {len(boundaries)} markers, "
            f"this video needs {last + 2}"
        )

    def shift(seconds: float, offset: float) -> float:
        return max(round(seconds + offset, 3), 0.0)

    audio_start = shift(boundaries[first].start, timing.effective_start_offset)
    audio_end = shift(boundaries[last + 1].start, timing.end_offset)
    if audio_duration is not None:
        audio_end = min(audio_end, audio_duration)
    if audio_end <= audio_start:
        raise TimelineError("The video would have no length; check the markers and offsets")

    segments = []
    for index in range(first, last + 1):
        start = audio_start if index == first else shift(boundaries[index].start, timing.offset)
        end = audio_end if index == last else shift(boundaries[index + 1].start, timing.offset)
        following = boundaries[index + 1]
        text_end = shift(following.gap_start, timing.offset) if following.gap_start is not None else end
        text_end = min(max(text_end, start), end)
        if end <= start:
            raise TimelineError(
                f"Line {lines[index].number} has no length (markers out of order?)"
            )
        segments.append(
            Segment(
                line=lines[index],
                start=round(start - audio_start, 3),
                end=round(end - audio_start, 3),
                text_end=round(text_end - audio_start, 3),
            )
        )

    return Timeline(audio_start, audio_end, segments)
