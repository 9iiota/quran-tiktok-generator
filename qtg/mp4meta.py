"""Changing the duration shown in an MP4's header (the 'mvhd' box).

TikTok sometimes mutes Qur'an recitations longer than a minute. Setting the
movie header's duration lower (e.g. 59s) avoids that, while the audio and
video streams, and so the real playback length, stay untouched.

Unlike a plain search for the bytes 'mvhd' (which can also occur inside the
audio/video data), this walks the MP4 box structure to the real header, and it
converts seconds using the file's own timescale instead of assuming
milliseconds. Only those 4 (or 8) bytes are rewritten, in place.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator


@dataclass(frozen=True)
class MovieHeader:
    offset: int  # where the duration field starts in the file
    version: int  # 0 = 32-bit duration, 1 = 64-bit
    timescale: int  # units per second
    duration: int  # in timescale units

    @property
    def seconds(self) -> float:
        return self.duration / self.timescale


def _boxes(file: BinaryIO, start: int, end: int) -> Iterator[tuple[str, int, int, int]]:
    """Yield (type, box start, header size, box size) for the boxes in [start, end)."""
    position = start
    while position + 8 <= end:
        file.seek(position)
        header = file.read(8)
        if len(header) < 8:
            return
        size, kind = struct.unpack(">I4s", header)
        header_size = 8
        if size == 1:
            size = struct.unpack(">Q", file.read(8))[0]
            header_size = 16
        elif size == 0:
            size = end - position
        if size < header_size:
            raise ValueError(f"Corrupt MP4: box '{kind!r}' at {position} has size {size}")
        yield kind.decode("latin-1"), position, header_size, size
        position += size


def read_header(path: Path) -> MovieHeader:
    with open(path, "rb") as file:
        file.seek(0, 2)
        length = file.tell()
        for kind, start, header_size, size in _boxes(file, 0, length):
            if kind != "moov":
                continue
            for inner, inner_start, inner_header, _ in _boxes(file, start + header_size, start + size):
                if inner != "mvhd":
                    continue
                file.seek(inner_start + inner_header)
                version = file.read(1)[0]
                file.read(3)  # flags
                if version == 1:
                    file.read(16)  # creation + modification time (64-bit)
                    timescale, duration = struct.unpack(">IQ", file.read(12))
                    offset = inner_start + inner_header + 4 + 16 + 4
                else:
                    file.read(8)
                    timescale, duration = struct.unpack(">II", file.read(8))
                    offset = inner_start + inner_header + 4 + 8 + 4
                return MovieHeader(offset, version, timescale, duration)
    raise ValueError(f"{path} has no MP4 movie header (moov/mvhd)")


def set_duration(path: Path, seconds: float) -> tuple[float, float]:
    """Set the header duration. Returns (old seconds, new seconds)."""
    header = read_header(path)
    value = int(round(seconds * header.timescale))
    with open(path, "rb+") as file:
        file.seek(header.offset)
        if header.version == 1:
            file.write(struct.pack(">Q", value))
        else:
            file.write(struct.pack(">I", min(value, 0xFFFFFFFF)))
    return header.seconds, value / header.timescale


def stream_seconds(path: Path) -> float:
    """The real length: the longest track (track headers aren't changed)."""
    longest = 0.0
    header = read_header(path)
    with open(path, "rb") as file:
        file.seek(0, 2)
        length = file.tell()
        for kind, start, header_size, size in _boxes(file, 0, length):
            if kind != "moov":
                continue
            for trak, t_start, t_header, t_size in _boxes(file, start + header_size, start + size):
                if trak != "trak":
                    continue
                for box, b_start, b_header, _ in _boxes(file, t_start + t_header, t_start + t_size):
                    if box != "tkhd":
                        continue
                    file.seek(b_start + b_header)
                    version = file.read(1)[0]
                    file.read(3)
                    if version == 1:
                        file.read(16 + 4 + 4)  # times, track id, reserved
                        duration = struct.unpack(">Q", file.read(8))[0]
                    else:
                        file.read(8 + 4 + 4)
                        duration = struct.unpack(">I", file.read(4))[0]
                    longest = max(longest, duration / header.timescale)  # tkhd uses mvhd's timescale
    return longest
