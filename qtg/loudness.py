"""Making every video equally loud.

The part of the recording a video uses is measured (EBU R128 integrated
loudness, in LUFS) and turned up or down by one fixed amount, so the recitation
keeps its own dynamics: a quiet passage stays quieter than a loud one. Peaks
that would end up above the ceiling are held down by a limiter.
"""

from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .ffmpeg import ffmpeg

PEAK_CEILING = -1.5  # dBTP; leaves room for what AAC encoding adds
MAX_BOOST = 20.0  # dB; more would mostly bring up the noise of a (nearly) silent recording
SAMPLE_RATE = 44100


@dataclass(frozen=True)
class Loudness:
    integrated: float  # LUFS
    peak: float  # dBTP


def _run(arguments: list[str], path: Path) -> str:
    result = subprocess.run(
        [ffmpeg(), "-hide_banner", "-nostats", "-nostdin", "-y", "-i", str(path), "-vn", *arguments],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode != 0:
        raise ValueError(f"Can't normalize the loudness of {path.name}: {result.stderr.strip()[-300:]}")
    return result.stderr


def _excerpt(start: float, end: Optional[float]) -> str:
    """Filters that cut out a part, exact to the sample, as the stereo it's played in
    (a mono recording is 3 dB louder once it comes out of both speakers)."""
    trim = f"atrim=start={max(start, 0):.6f}" + ("" if end is None else f":end={end:.6f}")
    return f"{trim},asetpts=PTS-STARTPTS,aformat=channel_layouts=stereo"


def measure(path: Path, start: float = 0.0, end: Optional[float] = None) -> Optional[Loudness]:
    """How loud (part of) a recording is; None if it's silent."""
    log = _run(["-af", f"{_excerpt(start, end)},loudnorm=print_format=json", "-f", "null", "-"], path)
    try:
        data = json.loads(log[log.rindex("{"):log.rindex("}") + 1])
        loudness = Loudness(float(data["input_i"]), float(data["input_tp"]))
    except (ValueError, KeyError) as error:
        raise ValueError(f"Can't measure the loudness of {path.name}") from error
    return loudness if math.isfinite(loudness.integrated) else None


def gain_for(loudness: Optional[Loudness], target: float) -> float:
    """How many dB to turn it up (or, negative, down)."""
    return min(target - loudness.integrated, MAX_BOOST) if loudness else 0.0


def normalize(path: Path, output: Path, target: float, start: float = 0.0,
              end: Optional[float] = None) -> float:
    """Write that part of a recording to a WAV file at `target` LUFS. Returns the gain in dB."""
    loudness = measure(path, start, end)
    gain = gain_for(loudness, target)
    # In floating point, so nothing clips before the limiter.
    filters = f"{_excerpt(start, end)},aformat=sample_fmts=dblp,volume={gain:.3f}dB:precision=double"
    if loudness and loudness.peak + gain > PEAK_CEILING:
        # At 4x the sample rate it also sees the peaks between samples (true peak).
        limit = 10 ** (PEAK_CEILING / 20)
        filters += (f",aresample={SAMPLE_RATE * 4},"
                    f"alimiter=limit={limit:.4f}:attack=5:release=100:level=false")
    _run(["-af", filters, "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(output)], path)
    return gain
