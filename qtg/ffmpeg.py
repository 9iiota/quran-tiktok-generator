"""Finding FFmpeg: the system's if it's installed, else the one pip installs.

imageio-ffmpeg (a MoviePy dependency) ships an ffmpeg executable, so the app
works without installing FFmpeg. It has no ffprobe: use ffprobe() and fall back
when it returns None.
"""

from __future__ import annotations

import shutil
from functools import lru_cache
from typing import Optional


@lru_cache(maxsize=None)
def ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


@lru_cache(maxsize=None)
def ffprobe() -> Optional[str]:
    return shutil.which("ffprobe")
