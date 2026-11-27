"""Changing global settings in settings.yaml from the app or the terminal.

Only the value on the setting's own line is changed: comments, alignment and
everything else in the file stay exactly as they were. A setting that isn't in
the file yet is added under its section. The new file is checked by loading it
before it replaces the old one, and the previous version is kept as
settings.yaml.bak.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Optional

import yaml

from . import config

X264_PRESETS = ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow",
                "slower", "veryslow"]


@dataclass(frozen=True)
class Setting:
    path: tuple[str, ...]  # e.g. ("defaults", "video", "min_clip_duration")
    label: str
    help: str
    kind: str  # float, int, bool, choice, text
    default: Any = None
    choices: tuple = ()
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    nullable: bool = False  # "off" allowed (written as null)
    unit: str = ""
    null_label: str = "off"  # how an empty value is shown

    @property
    def key(self) -> str:
        return ".".join(self.path)

    @property
    def has_default(self) -> bool:
        """Whether 'reset to default' makes sense (the default account has none)."""
        return self.path != ("default_account",) and (self.default is not None or self.nullable)

    def is_default(self, value: Any) -> bool:
        if value is None or self.default is None:
            return value is None and self.default is None
        if self.kind in ("float", "int"):
            try:
                return float(value) == float(self.default)
            except (TypeError, ValueError):
                return False
        return value == self.default


@dataclass(frozen=True)
class Section:
    title: str
    help: str
    settings: list[Setting] = field(default_factory=list)


def _default(cls, name):
    return next(f.default for f in fields(cls) if f.name == name)


def schema(settings: Optional[config.Settings] = None) -> list[Section]:
    V, T, X, U, H = (config.VideoSettings, config.Timing, config.TextSettings,
                     config.UploadSettings, config.HarvestSettings)
    video = ("defaults", "video")
    accounts = tuple(sorted(settings.accounts)) if settings else ()
    return [
        Section("Footage", "The background footage of new videos (all accounts, unless an account overrides it).", [
            Setting(video + ("min_clip_duration",), "Minimum clip length",
                    "Shortest piece of footage shown; shorter source clips are skipped.", "float",
                    _default(V, "min_clip_duration"), minimum=0.1, maximum=30, unit="s"),
            Setting(video + ("clip_speed",), "Footage speed", "Playback speed of the footage (1 = normal).",
                    "float", _default(V, "clip_speed"), minimum=0.1, maximum=4, unit="×"),
            Setting(video + ("cut_on_lines",), "New clip at every line",
                    "Off = footage runs on across lines and verses (like the Continuous footage option).", "bool",
                    _default(V, "cut_on_lines")),
            Setting(video + ("allow_duplicate_clips",), "Reuse clips",
                    "Off = no clip is used twice until every clip has been used.", "bool",
                    _default(V, "allow_duplicate_clips")),
            Setting(video + ("allow_mirrored_clips",), "Mirror clips", "Randomly flip footage horizontally.",
                    "bool", _default(V, "allow_mirrored_clips")),
            Setting(video + ("background_mode",), "Background", "Moving footage, or one still frame per line.",
                    "choice", _default(V, "background_mode"), choices=("video", "image")),
            Setting(video + ("fps",), "Frame rate", "Empty = the footage's own frame rate (max 60).",
                    "float", _default(V, "fps"), minimum=10, maximum=60, nullable=True, unit="fps",
                    null_label="auto"),
        ]),
        Section("Timing & text", "How text lines up with the recitation.", [
            Setting(("defaults", "timing", "offset"), "Line offset",
                    "Seconds added to every line start (negative = earlier).", "float",
                    _default(T, "offset"), minimum=-5, maximum=5, unit="s"),
            Setting(("defaults", "timing", "end_offset"), "End offset",
                    "Seconds added to the end of every video (a video can override it).", "float",
                    _default(T, "end_offset"), minimum=-10, maximum=10, unit="s"),
            Setting(("defaults", "text", "fade"), "Text fade", "Fade in/out of every text.", "float",
                    _default(X, "fade"), minimum=0, maximum=3, unit="s"),
        ]),
        Section("Encoding & TikTok", "Quality and the header trick against muted long recitations.", [
            Setting(video + ("encoder_preset",), "Encoder preset",
                    "Slower = smaller file at the same quality, but takes longer.", "choice",
                    _default(V, "encoder_preset"), choices=tuple(X264_PRESETS)),
            Setting(video + ("audio_bitrate",), "Audio quality", "Audio bitrate.", "choice",
                    _default(V, "audio_bitrate"), choices=("128k", "160k", "192k", "256k", "320k")),
            Setting(video + ("metadata_duration",), "Header duration",
                    "Duration written in the header of long videos. Empty = never change it.", "float",
                    _default(V, "metadata_duration"), minimum=1, maximum=600, nullable=True, unit="s"),
            Setting(video + ("metadata_duration_from",), "…for videos from",
                    "Videos at least this long get the header duration above.", "float",
                    _default(V, "metadata_duration_from"), minimum=1, maximum=3600, unit="s"),
        ]),
        Section("Random picks", "'Make a random video'.", [
            Setting(("random", "repeat_penalty"), "Repeat penalty",
                    "Every extra time a video was made makes it this many times less likely.", "float",
                    4.0, minimum=1, maximum=100, unit="×"),
        ]),
        Section("After making a video", "The review question, uploading and the caption.", [
            Setting(("upload", "review"), "Ask what to do", "Play / upload / again / delete question (terminal).",
                    "bool", _default(U, "review")),
            Setting(("upload", "autoplay"), "Play right away", "Play new videos without waiting for [p] (terminal).",
                    "bool", _default(U, "autoplay")),
            Setting(("upload", "beep"), "Beep", "Beep when a video is ready (terminal).", "bool", _default(U, "beep")),
            Setting(("upload", "show_file"), "Show file in Explorer", "When uploading, select the video in Explorer.",
                    "bool", _default(U, "show_file")),
            Setting(("upload", "copy_caption"), "Copy caption", "When uploading, put the caption on the clipboard.",
                    "bool", _default(U, "copy_caption")),
            Setting(("upload", "caption"), "Caption", "Fields: {surah} {chapter} {verses} {reciter}.", "text",
                    _default(U, "caption")),
            Setting(("upload", "caption_without_reciter"), "Caption (Unknown reciter)",
                    "Fields: {surah} {chapter} {verses}.", "text", _default(U, "caption_without_reciter")),
        ]),
        Section("General", "", [
            Setting(("default_account",), "Default account", "Used when no account is chosen (terminal).",
                    "choice", settings.default_account if settings else None, choices=accounts),
        ]),
        Section("Clip harvesting", "'python -m qtg harvest': finding background clips in a movie.", [
            Setting(("harvest", "min_length"), "Shortest clip", "", "float", _default(H, "min_length"),
                    minimum=0.5, maximum=60, unit="s"),
            Setting(("harvest", "max_length"), "Longest clip", "Longer stretches are split.", "float",
                    _default(H, "max_length"), minimum=1, maximum=600, unit="s"),
            Setting(("harvest", "min_motion"), "Minimum motion",
                    "Picture widths per second; higher = only clearly moving shots.", "float",
                    _default(H, "min_motion"), minimum=0, maximum=1),
            Setting(("harvest", "people_threshold"), "People strictness",
                    "0-1: lower = stricter about people and animals.", "float",
                    _default(H, "people_threshold"), minimum=0, maximum=1),
            Setting(("harvest", "detector_threshold"), "Person detector",
                    "0-1: lower = less certain finds count too.", "float",
                    _default(H, "detector_threshold"), minimum=0, maximum=1),
            Setting(("harvest", "text_threshold"), "Text strictness",
                    "0-1: lower = stricter about text, credits and black frames.", "float",
                    _default(H, "text_threshold"), minimum=0, maximum=1),
            Setting(("harvest", "dark_threshold"), "Darkness cut-off", "Darker frames (0-255) are left out.",
                    "float", _default(H, "dark_threshold"), minimum=0, maximum=255),
            Setting(("harvest", "crf"), "Clip quality", "Lower = better and bigger (x264 CRF).", "int",
                    _default(H, "crf"), minimum=0, maximum=51),
        ]),
    ]


def all_settings(settings: Optional[config.Settings] = None) -> dict[str, Setting]:
    return {s.key: s for section in schema(settings) for s in section.settings}


def find(key: str, settings: Optional[config.Settings] = None) -> Setting:
    """A setting by its full key or a unique last part (e.g. 'min_clip_duration')."""
    known = all_settings(settings)
    if key in known:
        return known[key]
    matches = [s for k, s in known.items() if k.endswith("." + key) or k.split(".")[-1] == key]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise config.ConfigError(f"'{key}' is ambiguous: {', '.join(m.key for m in matches)}")
    raise config.ConfigError(f"Unknown setting '{key}'. 'python -m qtg settings' lists them all.")


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------


def _get(data: Any, path: tuple[str, ...]) -> tuple[bool, Any]:
    for part in path:
        if not isinstance(data, dict) or part not in data:
            return False, None
        data = data[part]
    return True, data


def current_values(settings: config.Settings, path: Path = config.SETTINGS_FILE) -> list[dict]:
    """Every editable setting with its value (or default) and accounts that override it."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    accounts = raw.get("accounts") or {}
    result = []
    for section in schema(settings):
        items = []
        for s in section.settings:
            present, value = _get(raw, s.path)
            overridden = []
            if s.path[0] == "defaults":
                overridden = [name for name, acc in accounts.items()
                              if _get(acc or {}, s.path[1:])[0]]
            items.append({"key": s.key, "label": s.label, "help": s.help, "kind": s.kind,
                          "value": value if present else s.default, "in_file": present,
                          "choices": list(s.choices), "min": s.minimum, "max": s.maximum,
                          "nullable": s.nullable, "unit": s.unit, "null_label": s.null_label,
                          "default": s.default if s.has_default else None,
                          "has_default": s.has_default,
                          "is_default": s.has_default and s.is_default(value if present else s.default),
                          "overridden_by": overridden})
        result.append({"title": section.title, "help": section.help, "settings": items})
    return result


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------


def coerce(setting: Setting, value: Any) -> Any:
    """Check and convert a value typed by the user (text from the terminal is fine)."""
    if isinstance(value, str):
        value = value.strip()
        if setting.nullable and value.lower() in ("", "null", "none", "off"):
            return None
    if value is None:
        if setting.nullable:
            return None
        raise config.ConfigError(f"{setting.label} needs a value")
    if setting.kind == "bool":
        if isinstance(value, bool):
            return value
        text = str(value).lower()
        if text in ("true", "yes", "on", "1"):
            return True
        if text in ("false", "no", "off", "0"):
            return False
        raise config.ConfigError(f"{setting.label}: use on/off (or true/false)")
    if setting.kind in ("float", "int"):
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise config.ConfigError(f"{setting.label}: '{value}' is not a number") from None
        if setting.kind == "int":
            if number != int(number):
                raise config.ConfigError(f"{setting.label}: use a whole number")
            number = int(number)
        if setting.minimum is not None and number < setting.minimum:
            raise config.ConfigError(f"{setting.label}: at least {setting.minimum:g}")
        if setting.maximum is not None and number > setting.maximum:
            raise config.ConfigError(f"{setting.label}: at most {setting.maximum:g}")
        return number
    if setting.kind == "choice":
        if str(value) not in [str(c) for c in setting.choices]:
            raise config.ConfigError(f"{setting.label}: choose one of {', '.join(map(str, setting.choices))}")
        return str(value)
    return str(value)


def yaml_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:g}" if value == int(value) and abs(value) < 1e15 else repr(value)
    if isinstance(value, int):
        return str(value)
    text = str(value)
    plain_ok = (re.fullmatch(r"[A-Za-z0-9_./\-+][A-Za-z0-9_./\-+ ]*", text) is not None
                and yaml.safe_load(text) == text)
    return text if plain_ok else json.dumps(text, ensure_ascii=False)


_KEY_LINE = r"^(?P<indent>[ ]*)(?P<key>{key}):(?P<rest>.*?)(?P<nl>\r?\n)?$"


def _split_value_comment(rest: str) -> tuple[str, str]:
    """' 1.25      # comment' -> (' 1.25      ', '# comment'), ignoring # inside quotes."""
    quote = None
    for i, ch in enumerate(rest):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or rest[i - 1] in " \t"):
            return rest[:i], rest[i:]
    return rest, ""


def set_in_text(text: str, path: tuple[str, ...], value: Any) -> str:
    """Return `text` with the value at `path` replaced (or added), nothing else touched."""
    lines = text.splitlines(keepends=True)
    start, end, parent_indent = 0, len(lines), -1
    for depth, key in enumerate(path):
        pattern = re.compile(_KEY_LINE.format(key=re.escape(key)))
        block_indent, found = None, None
        for j in range(start, end):
            stripped = lines[j].lstrip(" ")
            if not stripped.strip() or stripped.startswith("#"):
                continue
            indent = len(lines[j]) - len(stripped)
            if indent <= parent_indent:
                end = j
                break
            if block_indent is None:
                block_indent = indent
            if indent == block_indent and pattern.match(lines[j]):
                found = j
                break
        if found is None:
            # Not in the file yet: add it (and any missing parents) at the end of this block.
            indent = " " * (block_indent if block_indent is not None else parent_indent + 2 if depth else 0)
            insert_at = end
            while insert_at > start and not lines[insert_at - 1].strip():
                insert_at -= 1
            if insert_at and not lines[insert_at - 1].endswith("\n"):
                lines[insert_at - 1] += "\n"
            new = []
            for extra, part in enumerate(path[depth:]):
                pad = indent + "  " * extra
                if extra == len(path) - depth - 1:
                    new.append(f"{pad}{part}: {yaml_scalar(value)}\n")
                else:
                    new.append(f"{pad}{part}:\n")
            if depth == 0 and insert_at and lines[insert_at - 1].strip():
                new.insert(0, "\n")
            lines[insert_at:insert_at] = new
            return "".join(lines)
        if depth < len(path) - 1:
            parent_indent = len(lines[found]) - len(lines[found].lstrip(" "))
            start, end = found + 1, len(lines)
            continue
        match = pattern.match(lines[found])
        old_value, comment = _split_value_comment(match.group("rest"))
        if old_value.strip().startswith(("{", "[")) or old_value.strip() in ("|", ">"):
            raise config.ConfigError(f"{'.'.join(path)} is not a single value in settings.yaml")
        new_value = " " + yaml_scalar(value)
        if comment:  # keep the comment in its column
            new_value = new_value.ljust(len(old_value)) if len(new_value) < len(old_value) else new_value + " "
        lines[found] = f"{match.group('indent')}{key}:{new_value}{comment}{match.group('nl') or ''}"
        return "".join(lines)
    return text


def reset_changes(settings: config.Settings, keys: Optional[list[str]] = None,
                  path: Path = config.SETTINGS_FILE) -> dict[str, Any]:
    """{key: default} for the given settings (all when keys is None) that aren't at their default."""
    known = all_settings(settings)
    targets = [find(k, settings) for k in keys] if keys else list(known.values())
    changes = {}
    for item in (i for s in current_values(settings, path) for i in s["settings"]):
        setting = known[item["key"]]
        if setting in targets and setting.has_default and not item["is_default"]:
            changes[setting.key] = setting.default
    if keys and not any(s.has_default for s in targets):
        raise config.ConfigError(f"{targets[0].label} has no default to reset to")
    return changes


def save(changes: dict[str, Any], settings: config.Settings,
         path: Path = config.SETTINGS_FILE) -> list[tuple[str, Any, Any]]:
    """Apply {setting key: value} to settings.yaml. Returns [(key, old, new)] that changed."""
    known = all_settings(settings)
    text = path.read_text(encoding="utf-8")
    raw = yaml.safe_load(text) or {}
    done = []
    for key, value in changes.items():
        setting = known.get(key) or find(key, settings)
        new = coerce(setting, value)
        present, old = _get(raw, setting.path)
        old = old if present else setting.default
        if present and old == new and type(old) is type(new):
            continue
        if not present and new == setting.default:
            continue
        text = set_in_text(text, setting.path, new)
        done.append((setting.key, old, new))
    if not done:
        return []
    check = yaml.safe_load(text) or {}
    for key, _, new in done:  # the edit landed where it should
        if _get(check, known[key].path) != (True, new):
            raise config.ConfigError(f"Could not change {key} safely; settings.yaml left as it was")
    temp = path.with_name(path.name + ".new")
    temp.write_text(text, encoding="utf-8")
    try:
        config.load(temp)  # the app must still start with these settings
    except Exception as error:
        temp.unlink(missing_ok=True)
        raise config.ConfigError(f"Not saved: {error}") from None
    path.with_name(path.name + ".bak").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    temp.replace(path)
    return done
