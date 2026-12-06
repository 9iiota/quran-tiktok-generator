"""The recitation library: one folder per recitation.

    assets/surahs/<Reciter>/<Surah> (<chapter>.<first>-<last>)/
        audio.mp3          the recitation (or audio.wav)
        Markers.csv        Adobe Audition marker export (line timings)
        chapter.csv        the lines: verse, ar, en, nl, ...
        videos.yaml        optional: which videos (cuts) to make from it

Nothing else is needed to add a recitation: no code changes, no presets file.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from typing import Iterable, Optional

import yaml

from . import quran
from .config import ConfigError, Timing, build
from .markers import MARKERS_FILE, TIMESTAMPS_FILE, Boundary, load_boundaries

LINES_FILE = "chapter.csv"
VIDEOS_FILE = "videos.yaml"
AUDIO_EXTENSIONS = (".wav", ".mp3", ".m4a", ".flac")
FOLDER_PATTERN = re.compile(r"\((\d+)\.(\d+)(?:\s*[-_]\s*(\d+))?\)(?!.*\(\d+\.\d+)")
VERSE_COLUMN = "verse"
ARABIC_COLUMN = "ar"
IGNORED_COLUMNS = {"timestamps", ""}
HIDDEN_RECITER_NAMES = {"unknown", ""}


# --------------------------------------------------------------------------
# Lines (chapter.csv)
# --------------------------------------------------------------------------


class NeedsNumbering(ValueError):
    """chapter.csv has no verse numbers yet."""


@dataclass(frozen=True)
class Line:
    number: int  # 1-based row number in chapter.csv (header excluded)
    verse: int  # the verse this line belongs to
    starts_verse: bool  # True on the first line of a verse
    arabic: str
    translations: dict[str, str] = field(default_factory=dict)


def parse_verse_cell(value: str, chapter: int) -> Optional[int]:
    value = value.strip()
    if not value:
        return None
    match = re.fullmatch(r"(?:(\d+)\s*:\s*)?(\d+)", value)
    if not match:
        raise ValueError(f"Invalid verse '{value}' (expected e.g. '{chapter}:5')")
    if match.group(1) and int(match.group(1)) != chapter:
        raise ValueError(f"Verse '{value}' belongs to chapter {match.group(1)}, not {chapter}")
    return int(match.group(2))


def read_lines(path: Path, chapter: int) -> tuple[list[Line], list[str]]:
    """Read chapter.csv. Returns the lines and the translation languages present.

    Fully blank rows are skipped. A verse number marks the first line of a
    verse; following lines with an empty verse cell continue it. Repeating a
    verse number that already appeared (e.g. the reciter repeats a phrase)
    also counts as a continuation, so copying a row is safe.
    """
    with open(path, encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        columns = [c.strip() for c in (reader.fieldnames or [])]
        if VERSE_COLUMN not in columns or ARABIC_COLUMN not in columns:
            raise ValueError(f"{path} must have '{VERSE_COLUMN}' and '{ARABIC_COLUMN}' columns")
        languages = [c for c in columns if c not in IGNORED_COLUMNS | {VERSE_COLUMN, ARABIC_COLUMN}]

        lines: list[Line] = []
        seen: set[int] = set()
        current: Optional[int] = None
        for row in reader:
            row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
            content = [row.get(VERSE_COLUMN, ""), row.get(ARABIC_COLUMN, "")]
            content += [row.get(lang, "") for lang in languages]
            if not any(content):
                continue
            number = len(lines) + 1
            try:
                verse = parse_verse_cell(row.get(VERSE_COLUMN, ""), chapter)
            except ValueError as error:
                raise ValueError(f"{path}, line {number}: {error}") from None
            starts = verse is not None and verse not in seen
            if verse is not None:
                seen.add(verse)
                current = verse if starts else current
            if current is None:
                raise NeedsNumbering(
                    f"{path}: the first line has no verse number. Run 'qtg number' to fill "
                    "them in automatically (or type them in the 'verse' column)."
                )
            lines.append(
                Line(
                    number=number,
                    verse=current,
                    starts_verse=starts,
                    arabic=row.get(ARABIC_COLUMN, ""),
                    translations={lang: row.get(lang, "") for lang in languages},
                )
            )
    return lines, languages


def write_lines(path: Path, chapter: int, lines: list[Line], languages: list[str]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([VERSE_COLUMN, ARABIC_COLUMN, *languages])
        for line in lines:
            verse = f"{chapter}:{line.verse}" if line.starts_verse else ""
            writer.writerow([verse, line.arabic, *(line.translations.get(l, "") for l in languages)])


def add_translation(
    path: Path, chapter: int, language: str, translations: list[str]
) -> bool:
    """Add a language column to chapter.csv.

    Each verse's full translation goes on its first line. Returns True when
    some verses span several lines, meaning the user should split the
    translation by hand (the continuation lines are left empty).
    """
    lines, languages = read_lines(path, chapter)
    if language in languages:
        return False
    needs_split = False
    updated = []
    for line in lines:
        text = translations[line.verse - 1] if line.starts_verse else ""
        needs_split |= not line.starts_verse
        updated.append(replace(line, translations={**line.translations, language: text}))
    write_lines(path, chapter, updated, [*languages, language])
    return needs_split


# --------------------------------------------------------------------------
# Videos (videos.yaml)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class VideoSpec:
    first_verse: int
    last_verse: int
    timing: dict = field(default_factory=dict)  # Timing overrides
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    background: Optional[Path] = None  # one video used as background for everything
    background_x: Optional[int] = None  # pixel offset into that video (default: centred)
    background_y: Optional[int] = None
    background_start: Optional[float] = None  # seconds into the background video
    cut_on_lines: Optional[bool] = None  # None = the account's video.cut_on_lines
    name: Optional[str] = None

    @property
    def verses_label(self) -> str:
        if self.first_verse == self.last_verse:
            return str(self.first_verse)
        return f"{self.first_verse}-{self.last_verse}"

    @property
    def label(self) -> str:
        return self.name or self.verses_label

    def resolved_timing(self, base: Timing) -> Timing:
        values = {k: getattr(base, k) for k in ("offset", "start_offset", "end_offset")}
        values.update(self.timing)
        return Timing(**values)


def parse_verses(value) -> tuple[int, int]:
    if isinstance(value, int):
        return value, value
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return int(value[0]), int(value[1])
    match = re.fullmatch(r"\s*(\d+)\s*(?:[-_]\s*(\d+))?\s*", str(value))
    if not match:
        raise ValueError(f"Invalid verses '{value}' (expected e.g. 5 or '5-9')")
    first = int(match.group(1))
    return first, int(match.group(2) or first)


TIMING_KEYS = ("offset", "start_offset", "end_offset")
VIDEO_KEYS = {"verses", "name", "start_line", "end_line", "background", "background_x",
              "background_y", "background_start", "cut_on_lines", *TIMING_KEYS}
FOLDER_KEYS = {"reciter", "audio", "chapter", "videos", "cut_on_lines", *TIMING_KEYS}


# --------------------------------------------------------------------------
# Recitation
# --------------------------------------------------------------------------


class Recitation:
    def __init__(self, folder: Path):
        self.folder = folder
        self.config = self._read_config()

        match = FOLDER_PATTERN.search(folder.name)
        chapter = self.config.get("chapter") or (int(match.group(1)) if match else None)
        if chapter is None:
            raise ValueError(
                f"Cannot tell the chapter of '{folder.name}'. Name the folder like "
                f"'Al-Mulk (67.1-30)' or set 'chapter:' in {VIDEOS_FILE}."
            )
        self.chapter = quran.chapter(int(chapter))
        self.folder_verses = (
            (int(match.group(2)), int(match.group(3) or match.group(2))) if match else None
        )

    # -- identity ---------------------------------------------------------

    @property
    def reciter(self) -> str:
        return str(self.config.get("reciter") or self.folder.parent.name)

    @property
    def display_reciter(self) -> Optional[str]:
        """The name shown in the video, or None for unknown reciters."""
        return None if self.reciter.strip().lower() in HIDDEN_RECITER_NAMES else self.reciter

    @property
    def title(self) -> str:
        return f"{self.reciter} / {self.folder.name}"

    def matches(self, words: Iterable[str]) -> bool:
        haystack = _normalise(f"{self.reciter} {self.folder.name} {self.chapter.name}")
        return all(_normalise(w) in haystack for w in words)

    # -- files ------------------------------------------------------------

    @property
    def lines_path(self) -> Path:
        return self.folder / LINES_FILE

    @property
    def videos_path(self) -> Path:
        return self.folder / VIDEOS_FILE

    @property
    def has_markers(self) -> bool:
        return (self.folder / MARKERS_FILE).is_file() or (self.folder / TIMESTAMPS_FILE).is_file()

    @property
    def is_ready(self) -> bool:
        """Has both its lines and its timing, so videos can be made."""
        return self.lines_path.is_file() and self.has_markers

    @cached_property
    def audio_path(self) -> Path:
        if self.config.get("audio"):
            path = self.folder / self.config["audio"]
            if not path.is_file():
                raise FileNotFoundError(f"Audio file '{path}' (set in {VIDEOS_FILE}) not found")
            return path
        for name in ("audio.wav", "audio.mp3"):
            if (self.folder / name).is_file():
                return self.folder / name
        candidates = sorted(
            (p for p in self.folder.iterdir() if p.suffix.lower() in AUDIO_EXTENSIONS),
            key=lambda p: (AUDIO_EXTENSIONS.index(p.suffix.lower()), p.name.lower()),
        )
        if not candidates:
            raise FileNotFoundError(f"No audio file (audio.mp3 / audio.wav) in {self.folder}")
        return candidates[0]

    # -- data -------------------------------------------------------------

    @cached_property
    def _lines(self) -> tuple[list[Line], list[str]]:
        if not self.lines_path.is_file():
            raise FileNotFoundError(f"{self.lines_path} not found. Run 'qtg init' first.")
        return read_lines(self.lines_path, self.chapter.number)

    @property
    def lines(self) -> list[Line]:
        return self._lines[0]

    @property
    def languages(self) -> list[str]:
        return self._lines[1]

    def reload(self) -> None:
        self.__dict__.pop("_lines", None)
        self.__dict__.pop("boundaries", None)

    @cached_property
    def boundaries(self) -> list[Boundary]:
        return load_boundaries(self.folder)

    @property
    def verse_range(self) -> tuple[int, int]:
        """The verses that actually have lines (falls back to the folder name)."""
        if self.lines_path.is_file():
            verses = [line.verse for line in self.lines]
            if verses:
                return min(verses), max(verses)
        if self.folder_verses:
            return self.folder_verses
        raise ValueError(f"Cannot tell the verse range of {self.folder}")

    @cached_property
    def videos(self) -> list[VideoSpec]:
        folder_timing = {k: self.config[k] for k in TIMING_KEYS if k in self.config}
        entries = self.config.get("videos") or []
        if not entries:
            first, last = self.verse_range
            return [VideoSpec(first, last, timing=folder_timing)]

        specs = []
        for index, entry in enumerate(entries, start=1):
            where = f"{self.videos_path} (video {index})"
            if not isinstance(entry, dict):
                entry = {"verses": entry}
            unknown = set(entry) - VIDEO_KEYS
            if unknown:
                raise ConfigError(f"{where}: unknown key(s) {', '.join(sorted(unknown))}. "
                                  f"Allowed: {', '.join(sorted(VIDEO_KEYS))}")
            if "verses" not in entry:
                raise ConfigError(f"{where}: 'verses' is required")
            first, last = parse_verses(entry["verses"])
            timing = {**folder_timing, **{k: entry[k] for k in TIMING_KEYS if k in entry}}
            build(Timing, timing, where)  # validate
            background = entry.get("background")
            specs.append(
                VideoSpec(
                    first_verse=first,
                    last_verse=last,
                    timing=timing,
                    start_line=entry.get("start_line"),
                    end_line=entry.get("end_line"),
                    background=(self.folder / background) if background else None,
                    background_x=entry.get("background_x"),
                    background_y=entry.get("background_y"),
                    background_start=entry.get("background_start"),
                    cut_on_lines=entry.get("cut_on_lines", self.config.get("cut_on_lines")),
                    name=entry.get("name"),
                )
            )
        return specs

    def _read_config(self) -> dict:
        path = self.folder / VIDEOS_FILE
        if not path.is_file():
            return {}
        with open(path, encoding="utf-8") as file:
            data = yaml.safe_load(file) or {}
        if not isinstance(data, dict):
            raise ConfigError(f"{path} must be a mapping (e.g. 'videos: [...]')")
        unknown = set(data) - FOLDER_KEYS
        if unknown:
            raise ConfigError(f"{path}: unknown key(s) {', '.join(sorted(unknown))}. "
                              f"Allowed: {', '.join(sorted(FOLDER_KEYS))}")
        return data

    def __repr__(self) -> str:
        return f"Recitation({self.title!r})"


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def folder_name(chapter: quran.Chapter, first: int, last: int) -> str:
    verses = str(first) if first == last else f"{first}-{last}"
    return f"{chapter.name} ({chapter.number}.{verses})"


class Library:
    def __init__(self, root: Path):
        self.root = root

    def folders(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        return sorted(
            (f for reciter in self.root.iterdir() if reciter.is_dir()
             for f in reciter.iterdir() if f.is_dir() and f.name.lower() != "videos"),
            key=lambda p: (p.parent.name.lower(), p.name.lower()),
        )

    def recitations(self) -> list[Recitation]:
        result = []
        for folder in self.folders():
            try:
                result.append(Recitation(folder))
            except (ValueError, ConfigError) as error:
                print(f"Skipping {folder}: {error}")
        return result

    def find(self, words: Iterable[str]) -> list[Recitation]:
        words = list(words)
        return [r for r in self.recitations() if r.matches(words)]
