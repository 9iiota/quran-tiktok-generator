"""Choosing background footage for every line, as a reproducible plan.

A plan is plain data (saved next to each rendered video as ``.plan.json``),
so a video can be re-rendered with exactly the same footage via
``qtg make ... --plan file.plan.json``, or with the same random choices via
``--seed``.
"""

from __future__ import annotations

import json
import os
import uuid
import random
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional

from .config import Account, VideoSettings
from .timeline import Timeline

VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
END_MARGIN = 0.1  # seconds kept free at the end of every source clip
MAX_ATTEMPTS = 25


@dataclass(frozen=True)
class ClipInfo:
    duration: float
    width: int
    height: int
    fps: float


@dataclass
class ClipUse:
    clip: str  # path (relative to the project root when possible)
    start: float  # position in the source clip, in source seconds
    duration: float  # length in the final video, in seconds
    x: float = 0.5  # horizontal crop position: 0 = left edge, 1 = right edge
    y: float = 0.5
    mirror: bool = False
    still: bool = False  # True = freeze the frame at `start` (image mode)


@dataclass
class Plan:
    seed: Optional[int]
    speed: float
    segments: list[list[ClipUse]]
    # How the video was made (recitation, verses, account, options), so it can
    # be made again later. See pipeline.made_info.
    made: Optional[dict] = None

    def to_json(self) -> dict:
        data = {
            "seed": self.seed,
            "speed": self.speed,
            "segments": [[asdict(u) for u in uses] for uses in self.segments],
        }
        if self.made:
            data["made"] = self.made
        return data

    @classmethod
    def from_json(cls, data: dict) -> "Plan":
        return cls(
            seed=data.get("seed"),
            speed=data.get("speed", 1.0),
            segments=[[ClipUse(**u) for u in uses] for uses in data["segments"]],
            made=data.get("made"),
        )

    def save(self, path: Path) -> None:
        with open(path, "w", encoding="utf-8") as file:
            json.dump(self.to_json(), file, indent=1)

    @classmethod
    def load(cls, path: Path) -> "Plan":
        with open(path, encoding="utf-8") as file:
            return cls.from_json(json.load(file))


# --------------------------------------------------------------------------
# Probing clips (cached, so 800 clips are only inspected once)
# --------------------------------------------------------------------------


class ClipProbe:
    def __init__(self, cache_file: Path):
        self.cache_file = cache_file
        self._cache: dict[str, dict] = {}
        if cache_file.is_file():
            try:
                with open(cache_file, encoding="utf-8") as file:
                    self._cache = json.load(file)
            except (OSError, ValueError):
                self._cache = {}
        self._dirty = False

    def cached_duration(self, path: Path) -> Optional[float]:
        """The clip's length if it was measured before (and the file didn't change)."""
        try:
            stat = path.stat()
        except OSError:
            return None
        entry = self._cache.get(str(path.resolve()))
        if entry and entry.get("stamp") == f"{stat.st_size}:{int(stat.st_mtime)}":
            return entry["duration"]
        return None

    def __call__(self, path: Path) -> ClipInfo:
        stat = path.stat()
        key = str(path.resolve())
        stamp = f"{stat.st_size}:{int(stat.st_mtime)}"
        entry = self._cache.get(key)
        if not entry or entry.get("stamp") != stamp:
            from moviepy.video.io.ffmpeg_reader import ffmpeg_parse_infos

            infos = ffmpeg_parse_infos(str(path))
            if "video_size" not in infos:
                raise ValueError(f"{path} has no video stream")
            width, height = infos["video_size"]
            entry = {
                "stamp": stamp,
                "duration": float(infos["duration"]),
                "width": int(width),
                "height": int(height),
                "fps": float(infos.get("video_fps") or 30),
            }
            self._cache[key] = entry
            self._dirty = True
        return ClipInfo(entry["duration"], entry["width"], entry["height"], entry["fps"])

    def save(self) -> None:
        if self._dirty:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            # Keep entries another process (e.g. a render) saved meanwhile, and
            # write atomically so a reader never sees a half-written file.
            try:
                with open(self.cache_file, encoding="utf-8") as file:
                    self._cache = {**json.load(file), **self._cache}
            except (OSError, ValueError):
                pass
            temp = self.cache_file.with_name(f"{self.cache_file.name}.{uuid.uuid4().hex}.tmp")
            with open(temp, "w", encoding="utf-8") as file:
                json.dump(self._cache, file)
            os.replace(temp, self.cache_file)
            self._dirty = False


# --------------------------------------------------------------------------
# Planning
# --------------------------------------------------------------------------


DISABLED_FILE = "disabled.txt"  # in a clip folder: clips (file names) never used as footage


def disabled_clips(folder: Path) -> set[str]:
    """The file names listed in the folder's disabled.txt (lower case)."""
    path = folder / DISABLED_FILE
    if not path.is_file():
        return set()
    return {line.strip().lower() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")}


def set_disabled_clips(folder: Path, names: set[str]) -> None:
    """Write the folder's disabled.txt (removed when nothing is disabled)."""
    path = folder / DISABLED_FILE
    if not names:
        path.unlink(missing_ok=True)
        return
    path.write_text("# Clips in this folder that are never used as background footage.\n"
                    "# One file name per line; remove a line (or use the app) to use it again.\n"
                    + "".join(f"{n}\n" for n in sorted(names, key=str.lower)), encoding="utf-8")


def all_clips(folder: Path) -> list[Path]:
    """Every video in a clip folder, disabled ones included."""
    return [p for p in sorted(folder.iterdir()) if p.suffix.lower() in VIDEO_EXTENSIONS]


def find_clips(folders: tuple[Path, ...]) -> list[Path]:
    """The usable clips: every video in the folders except the disabled ones."""
    clips = []
    for folder in folders:
        if not folder.is_dir():
            raise FileNotFoundError(f"Background clip folder not found: {folder}")
        disabled = disabled_clips(folder)
        clips += [p for p in all_clips(folder) if p.name.lower() not in disabled]
    if not clips:
        raise FileNotFoundError(f"No (enabled) background clips found in: {', '.join(map(str, folders))}")
    return clips


class ClipPool:
    """Hands out clips without repeats until every clip has been used once."""

    def __init__(self, clips: list[Path], rng: random.Random, allow_duplicates: bool):
        self.clips = clips
        self.rng = rng
        self.allow_duplicates = allow_duplicates
        self._queue: list[Path] = []

    def next(self) -> Path:
        if self.allow_duplicates:
            return self.rng.choice(self.clips)
        if not self._queue:
            self._queue = self.clips[:]
            self.rng.shuffle(self._queue)
        return self._queue.pop()


def _relative(path: Path, root: Path) -> str:
    try:
        return Path(os.path.relpath(path, root)).as_posix()
    except ValueError:  # different drive
        return str(path)


def plan_random_clips(
    timeline: Timeline,
    account: Account,
    probe: Callable[[Path], ClipInfo],
    root: Path,
    seed: Optional[int] = None,
    cut_on_lines: Optional[bool] = None,
) -> Plan:
    """Pick footage. With cut_on_lines the footage changes at every new line;
    without it the footage runs continuously and only changes when a clip
    ends, so one clip can carry over from one verse into the next."""
    settings: VideoSettings = account.video
    if cut_on_lines is None:
        cut_on_lines = settings.cut_on_lines
    seed = seed if seed is not None else random.randrange(1_000_000)
    rng = random.Random(seed)
    pool = ClipPool(find_clips(account.clips), rng, settings.allow_duplicate_clips)
    speed = settings.clip_speed
    min_duration = settings.min_clip_duration

    def mirror() -> bool:
        return settings.allow_mirrored_clips and rng.random() < 0.5

    spans = [s.duration for s in timeline.segments] if cut_on_lines else [timeline.duration]
    segments: list[list[ClipUse]] = []
    for span in spans:
        uses: list[ClipUse] = []

        if settings.background_mode == "image":
            path = pool.next()
            info = probe(path)
            uses.append(ClipUse(_relative(path, root), round(rng.uniform(0, max(info.duration - END_MARGIN, 0)), 2),
                                span, round(rng.random(), 3), 0.5, mirror(), True))
            segments.append(uses)
            continue

        remaining = span
        attempts = 0
        tries = 0
        while remaining > 1e-3:
            tries += 1
            if tries > 1000:
                raise RuntimeError("Could not find usable background clips (are they all empty?)")
            path = pool.next()
            info = probe(path)
            length = max(info.duration - END_MARGIN, 0) / speed  # in output seconds
            if length <= 0.05:
                continue
            if length < min(min_duration, remaining) and attempts < MAX_ATTEMPTS:
                attempts += 1  # the whole clip is shorter than the minimum: try another
                continue
            offset = round(rng.uniform(0, max(length - min_duration, 0)), 2)
            available = length - offset
            take = min(available, remaining)
            leftover = remaining - take

            if 0 < leftover < min_duration:
                # Avoid a tiny sliver of footage at the end of the line: shorten
                # this clip so the next one gets at least min_duration, or try
                # another clip that is long enough to cover the rest.
                if take - (min_duration - leftover) >= min_duration:
                    take -= min_duration - leftover
                elif attempts < MAX_ATTEMPTS:
                    attempts += 1
                    continue

            uses.append(ClipUse(_relative(path, root), round(offset * speed, 3), round(take, 3),
                                round(rng.random(), 3), 0.5, mirror()))
            remaining = round(remaining - take, 3)
            attempts = 0
        segments.append(uses)

    return Plan(seed, speed, segments)


def plan_single_video(
    timeline: Timeline,
    video: Path,
    probe: Callable[[Path], ClipInfo],
    size: tuple[int, int],
    root: Path,
    x_pixels: Optional[int] = None,
    y_pixels: Optional[int] = None,
    start: Optional[float] = None,
) -> Plan:
    """Use one video as the whole background.

    By default it runs in sync with the audio (for the original recording of
    the recitation): the video starts at the same moment as the audio does.
    Pass `start` (seconds into the background video) for unrelated footage.
    """
    if not video.is_file():
        raise FileNotFoundError(f"Background video not found: {video}")
    info = probe(video)
    start = timeline.audio_start if start is None else float(start)
    if start + timeline.duration > info.duration + 0.05:
        raise ValueError(
            f"Background video {video.name} is {info.duration:.1f}s long, but this video needs "
            f"{timeline.duration:.1f}s of it starting at {start:.1f}s. Set 'background_start' "
            "in videos.yaml to an earlier point (e.g. 0)."
        )
    width, height = size
    scale = max(width / info.width, height / info.height)
    slack_x = info.width - width / scale
    slack_y = info.height - height / scale

    def fraction(pixels: Optional[int], slack: float) -> float:
        if pixels is None or slack <= 0:
            return 0.5
        return min(max(pixels / slack, 0.0), 1.0)

    use = ClipUse(
        clip=_relative(video, root),
        start=round(start, 3),
        duration=round(timeline.duration, 3),
        x=fraction(x_pixels, slack_x),
        y=fraction(y_pixels, slack_y),
    )
    return Plan(seed=None, speed=1.0, segments=[[use]])


def validate_plan(plan: Plan, timeline: Timeline, single: bool) -> None:
    # One segment = continuous footage for the whole video; otherwise one per line.
    allowed = {1} if single else {1, len(timeline.segments)}
    if len(plan.segments) not in allowed:
        raise ValueError(
            f"The plan has {len(plan.segments)} segment(s) but this video has "
            f"{len(timeline.segments)} lines. Was it made for a different video?"
        )
