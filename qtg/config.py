"""Loading ``settings.yaml`` into typed, validated settings.

Every account starts from ``defaults`` and may override any key of it, so a
new account usually needs only one or two lines.
"""

from __future__ import annotations

import copy
import dataclasses
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

ROOT = Path(__file__).resolve().parent.parent
# QTG_SETTINGS points at another settings file (the tests use their own).
SETTINGS_FILE = Path(os.environ.get("QTG_SETTINGS") or ROOT / "settings.yaml")
EXAMPLE_NAME = "settings.example.yaml"  # the template a new settings.yaml starts from


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class TextStyle:
    font: Path
    size: int
    width: float  # fraction of the video width
    y: float  # top of the text box, as a fraction of the video height
    color: Optional[str] = None  # None = the theme's text colour
    enabled: bool = True


@dataclass(frozen=True)
class TextSettings:
    arabic: TextStyle
    translation: TextStyle
    verse_number: TextStyle
    reciter: TextStyle
    fade: float = 0.5
    verse_number_format: str = "{chapter}:{verse}"


@dataclass(frozen=True)
class VideoSettings:
    size: tuple[int, int] = (576, 1024)
    fps: Optional[float] = None
    background_mode: str = "video"  # "video" or "image"
    clip_speed: float = 1.0
    min_clip_duration: float = 1.25
    allow_duplicate_clips: bool = False
    allow_mirrored_clips: bool = True
    cut_on_lines: bool = True  # False = footage runs on across lines and verses
    # Videos at least `metadata_duration_from` seconds long get `metadata_duration`
    # written as their header duration (TikTok mutes some long recitations).
    metadata_duration: Optional[float] = 59.0  # None = never change it
    metadata_duration_from: float = 60.0
    encoder_preset: str = "medium"
    audio_bitrate: str = "192k"
    loudness: Optional[float] = -14.0  # LUFS every video is brought to; None = leave the audio as it is

    def __post_init__(self):
        if self.loudness is not None and not -40 <= self.loudness <= -5:
            raise ConfigError("video.loudness must be between -40 and -5 (LUFS), or null for off")
        if self.background_mode not in ("video", "image"):
            raise ConfigError("video.background_mode must be 'video' or 'image'")
        if self.clip_speed <= 0:
            raise ConfigError("video.clip_speed must be positive")


@dataclass(frozen=True)
class Timing:
    """Seconds added to marker times. Negative = earlier."""

    offset: float = -0.2  # every line start
    start_offset: Optional[float] = None  # the video start (defaults to offset)
    end_offset: float = 0.0  # the video end

    @property
    def effective_start_offset(self) -> float:
        return self.offset if self.start_offset is None else self.start_offset


@dataclass(frozen=True)
class Theme:
    text_color: str
    shadow_color: tuple[int, int, int]
    shadow_opacity: float


@dataclass(frozen=True)
class Account:
    name: str
    language: str
    translation_id: int
    clips: tuple[Path, ...]
    theme: Theme
    video: VideoSettings
    timing: Timing
    text: TextSettings
    browser_profile: Optional[str] = None  # Brave profile name/folder; None = the account name


@dataclass(frozen=True)
class UploadSettings:
    review: bool = True  # after each new video ask: play / upload / again / delete
    autoplay: bool = False  # play the video right away instead of waiting for [p]
    beep: bool = True  # terminal beep when a video is ready
    browser: str = "auto"  # path to brave.exe (or another Chromium browser)
    url: str = "https://www.tiktok.com/tiktokstudio/upload"
    show_file: bool = True  # also open Explorer with the video selected, to drag it in
    copy_caption: bool = True  # put the caption on the clipboard, ready to paste
    caption: str = "{surah} ({chapter}:{verses}) - {reciter}"
    caption_without_reciter: str = "{surah} ({chapter}:{verses})"  # for Unknown reciters


@dataclass(frozen=True)
class HarvestSettings:
    """'python -m qtg harvest': finding background footage in a movie."""

    min_length: float = 2.0  # shortest clip, in seconds
    max_length: float = 15.0  # longer stretches are split into several clips
    min_motion: float = 0.004  # least motion (picture widths per second) to not look like a still
    people_threshold: float = 0.25  # chance (0-1) above which CLIP counts a person/animal
    detector_threshold: float = 0.35  # how sure (0-1) the person detector must be to count a find
    text_threshold: float = 0.5  # chance (0-1) above which a frame counts as text/black
    dark_threshold: float = 20.0  # frames darker than this (0-255) are skipped
    cut_threshold: float = 27.0  # colour change (0-255) that counts as a cut between shots
    trim: float = 0.3  # seconds left out after and before every cut
    model: str = "ViT-B-16"  # OpenCLIP model and weights
    pretrained: str = "laion2b_s34b_b88k"
    crf: int = 18  # x264 quality of the exported clips (lower = better, bigger)


@dataclass
class Settings:
    root: Path
    recitations_dir: Path
    output_dir: Path
    cache_dir: Path
    history_file: Path
    imagemagick: str
    random_repeat_chance: float  # percent: chance of a video made once more vs. the least made
    default_account: str
    languages: dict[str, int]
    upload: UploadSettings = field(default_factory=UploadSettings)
    harvest: HarvestSettings = field(default_factory=HarvestSettings)
    accounts: dict[str, Account] = field(default_factory=dict)
    file: Optional[Path] = None  # the settings.yaml these were loaded from

    def account(self, name: Optional[str]) -> Account:
        key = (name or self.default_account).lower().replace("-", "_")
        if key not in self.accounts:
            known = ", ".join(sorted(self.accounts))
            raise ConfigError(f"Unknown account '{name}'. Known accounts: {known}")
        return self.accounts[key]


# --------------------------------------------------------------------------


def deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def build(cls, data: Any, where: str):
    """Build a dataclass from a dict, with a readable error for typos."""
    if isinstance(data, cls):
        return data
    if not isinstance(data, dict):
        raise ConfigError(f"{where} must be a mapping, got {data!r}")
    names = {f.name for f in dataclasses.fields(cls)}
    unknown = set(data) - names
    if unknown:
        raise ConfigError(
            f"Unknown setting(s) in {where}: {', '.join(sorted(unknown))}. "
            f"Allowed: {', '.join(sorted(names))}"
        )
    try:
        return cls(**data)
    except TypeError as error:
        raise ConfigError(f"{where}: {error}") from None


def _repeat_chance(random_settings: dict) -> float:
    """random.repeat_chance in percent (older files: repeat_penalty N means 100/N %)."""
    if random_settings.get("repeat_chance") is not None:
        chance = float(random_settings["repeat_chance"])
    elif random_settings.get("repeat_penalty") is not None:
        penalty = float(random_settings["repeat_penalty"])
        if penalty < 1:
            raise ConfigError("random.repeat_penalty must be at least 1")
        chance = 100 / penalty
    else:
        chance = 25.0
    if not 0 <= chance <= 100:
        raise ConfigError("random.repeat_chance must be between 0 and 100 (percent)")
    return chance


def ensure_settings(path: Path = SETTINGS_FILE) -> bool:
    """Create settings.yaml from settings.example.yaml next to it if it doesn't exist yet.

    Returns True when it was just created (the first run after cloning)."""
    example = path.parent / EXAMPLE_NAME
    if path.is_file() or not example.is_file():
        return False
    path.write_bytes(example.read_bytes())
    return True


def load(path: Path = SETTINGS_FILE) -> Settings:
    ensure_settings(path)
    if not path.is_file():
        raise ConfigError(f"Settings file not found: {path}")
    with open(path, encoding="utf-8") as file:
        raw = yaml.safe_load(file) or {}

    root = path.parent
    paths = raw.get("paths", {})

    def resolve(value) -> Path:
        p = Path(value)
        return p if p.is_absolute() else (root / p)

    languages = {str(k): int(v) for k, v in raw.get("languages", {}).items()}
    themes = {
        name: build(Theme, {**t, "shadow_color": tuple(t.get("shadow_color", (0, 0, 0)))},
                    f"themes.{name}")
        for name, t in raw.get("themes", {}).items()
    }

    settings = Settings(
        file=path,
        root=root,
        recitations_dir=resolve(paths.get("recitations", "assets/surahs")),
        output_dir=resolve(paths.get("output", "output")),
        cache_dir=resolve(paths.get("cache", ".cache")),
        history_file=resolve(paths.get("history", "random_history.json")),
        random_repeat_chance=_repeat_chance(raw.get("random") or {}),
        imagemagick=str(raw.get("imagemagick", "auto")),
        default_account=str(raw.get("default_account", "")),
        languages=languages,
        upload=build(UploadSettings, raw.get("upload") or {}, "upload"),
        harvest=build(HarvestSettings, raw.get("harvest") or {}, "harvest"),
    )

    defaults = raw.get("defaults", {})
    accounts = raw.get("accounts") or {"default": {}}
    for name, overrides in accounts.items():
        merged = deep_merge(defaults, overrides or {})
        where = f"accounts.{name}"

        language = str(merged.get("language", "en"))
        if language not in languages:
            raise ConfigError(f"{where}: language '{language}' is not listed under 'languages'")
        theme_name = merged.get("theme", "dark")
        if theme_name not in themes:
            raise ConfigError(f"{where}: theme '{theme_name}' is not listed under 'themes'")

        text_raw = dict(merged.get("text", {}))
        for element in ("arabic", "translation", "verse_number", "reciter"):
            if element not in text_raw:
                raise ConfigError(f"{where}.text.{element} is missing")
            style = dict(text_raw[element])
            if "font" in style:
                style["font"] = resolve(style["font"])
            text_raw[element] = build(TextStyle, style, f"{where}.text.{element}")

        video_raw = dict(merged.get("video", {}))
        if "size" in video_raw:
            video_raw["size"] = tuple(video_raw["size"])

        account = Account(
            name=name,
            language=language,
            translation_id=languages[language],
            clips=tuple(resolve(c) for c in merged.get("clips", [])),
            theme=themes[theme_name],
            video=build(VideoSettings, video_raw, f"{where}.video"),
            timing=build(Timing, merged.get("timing", {}), f"{where}.timing"),
            text=build(TextSettings, text_raw, f"{where}.text"),
            browser_profile=merged.get("browser_profile"),
        )
        settings.accounts[name.lower()] = account

    if not settings.default_account:
        settings.default_account = next(iter(settings.accounts))
    settings.account(settings.default_account)  # validate it exists
    return settings
