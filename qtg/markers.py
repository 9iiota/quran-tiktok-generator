"""Reading timing markers.

Markers are exported from Adobe Audition (``Markers.csv``, tab separated).
Every marker starts a new line of text, except a marker of type ``Subclip``:
it marks the moment the *previous* line's text should fade out, while the
background video keeps running until the next marker starts the next line
(handy for breaths or long pauses).

The last marker is the end of the recitation. If it is missing, the end of
the audio file is used instead.

As a fallback, a plain ``timestamps.txt`` with one timestamp per line is also
accepted.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import timecode

MARKERS_FILE = "Markers.csv"
TIMESTAMPS_FILE = "timestamps.txt"
TEXT_GAP_TYPE = "subclip"


@dataclass(frozen=True)
class Boundary:
    """The start of a line (or the end of the recitation).

    ``gap_start`` is set when a Subclip marker preceded this boundary: the
    previous line's text ends at ``gap_start`` instead of at ``start``.
    """

    start: float
    gap_start: Optional[float] = None

    @property
    def text_end(self) -> float:
        """When the text of the line *before* this boundary should end."""
        return self.gap_start if self.gap_start is not None else self.start


@dataclass(frozen=True)
class Marker:
    time: float
    kind: str = "cue"


def read_markers(path: Path) -> list[Marker]:
    """Read an Adobe Audition marker export."""
    with open(path, encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        markers = []
        for row in reader:
            start = (row.get("Start") or "").strip()
            if not start:
                continue
            kind = (row.get("Type") or "cue").strip().lower()
            markers.append(Marker(timecode.parse(start), kind))
    return markers


def read_timestamps_txt(path: Path) -> list[Marker]:
    with open(path, encoding="utf-8-sig") as file:
        return [Marker(timecode.parse(line)) for line in file if line.strip()]


def to_boundaries(markers: list[Marker]) -> list[Boundary]:
    """Turn markers into line boundaries, folding Subclip markers into gaps."""
    boundaries: list[Boundary] = []
    pending_gap: Optional[float] = None

    for marker in sorted(markers, key=lambda m: m.time):
        if marker.kind == TEXT_GAP_TYPE:
            pending_gap = marker.time
            continue
        boundaries.append(Boundary(marker.time, pending_gap))
        pending_gap = None

    if pending_gap is not None:
        # A Subclip marker at the very end: treat it as the end of the text
        # with the recitation ending at the same moment.
        boundaries.append(Boundary(pending_gap))

    return boundaries


def load_boundaries(folder: Path) -> list[Boundary]:
    markers_path = folder / MARKERS_FILE
    timestamps_path = folder / TIMESTAMPS_FILE
    if markers_path.is_file():
        return to_boundaries(read_markers(markers_path))
    if timestamps_path.is_file():
        return to_boundaries(read_timestamps_txt(timestamps_path))
    raise FileNotFoundError(
        f"No {MARKERS_FILE} (or {TIMESTAMPS_FILE}) found in {folder}. "
        "Export your markers from Adobe Audition into this folder."
    )
