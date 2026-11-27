"""One-off migration from the original project (v1) to v2.

* Copies every recitation folder from ../assets/surahs to v2/assets/surahs.
  Large media files are hard-linked when possible (no extra disk space; the
  files behave as separate files except that editing one in place edits both).
  Old render output (Videos/ folders) and Audition peak files are skipped.
* Rewrites chapter.csv without the 'timestamps' column (Markers.csv is the
  single source of timing in v2) and without blank rows.
* Turns every preset in ../app/presets.py into an entry of the folder's
  videos.yaml. The presets file is parsed, not imported, so v1 is untouched.
* Copies fonts and hard-links background clips.

Usage (from the v2 folder):  python tools/migrate_v1.py [--dry-run]
"""

from __future__ import annotations

import argparse
import ast
import csv
import os
import shutil
import sys
from collections import defaultdict
from pathlib import Path, PureWindowsPath

V2 = Path(__file__).resolve().parent.parent
V1 = V2.parent
MEDIA = {".mp3", ".wav", ".mp4", ".mov", ".m4a", ".flac", ".mkv", ".webm"}
SKIP_DIRS = {"videos"}
SKIP_EXTENSIONS = {".pkf"}
DEFAULT_OFFSET = -0.2
DEFAULT_END_OFFSET = 0.0


def parse_presets(path: Path) -> dict[str, list[dict]]:
    """Return {recitation folder (relative to assets/surahs): [video dicts]}."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    presets_class = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Presets")
    by_folder: dict[str, list[dict]] = defaultdict(list)

    for node in presets_class.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
            continue
        name = node.targets[0].id
        call = node.value
        folder = ast.literal_eval(call.args[0])
        verses = ast.literal_eval(call.args[1])
        kwargs = {k.arg: k.value for k in call.keywords}

        video: dict = {}
        if isinstance(verses, int):
            video["verses"] = verses
        else:
            first, last = verses
            video["verses"] = first if first == last else f"{first}-{last}"

        tm = kwargs.get("time_modifiers")
        if tm is not None:
            values = {k.arg: ast.literal_eval(k.value) for k in tm.keywords}
            offset = values.get("timeModifier", DEFAULT_OFFSET)
            if offset != DEFAULT_OFFSET:
                video["offset"] = offset
            if values.get("startTimeModifier") is not None:
                video["start_offset"] = values["startTimeModifier"]
            end = values.get("endTimeModifier", DEFAULT_END_OFFSET)
            if end != DEFAULT_END_OFFSET:
                video["end_offset"] = end

        avs = kwargs.get("additional_video_settings")
        if avs is not None:
            values = {k.arg: ast.literal_eval(k.value) for k in avs.keywords}
            mapping = {"startLine": "start_line", "endLine": "end_line",
                       "backgroundVideoHorizontalOffset": "background_x",
                       "backgroundVideoVerticalOffset": "background_y"}
            for old, new in mapping.items():
                if values.get(old) is not None:
                    video[new] = values[old]
            if values.get("backgroundVideo"):
                video["background"] = PureWindowsPath(values["backgroundVideo"]).name
                video["name"] = "with video"
            if values.get("videoMap"):
                print(f"  note: {name} had a videoMap, which v1 ignored; not migrated")

        parts = PureWindowsPath(folder).parts
        relative = "/".join(parts[parts.index("surahs") + 1:])
        by_folder[relative].append({"_preset": name, **video})
    return by_folder


def link_or_copy(source: Path, target: Path, dry: bool) -> str:
    if target.exists():
        return "exists"
    if dry:
        return "would link"
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() in MEDIA:
        try:
            os.link(source, target)
            return "linked"
        except OSError:
            pass
    shutil.copy2(source, target)
    return "copied"


def convert_chapter_csv(source: Path, target: Path, dry: bool) -> None:
    with open(source, encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        columns = [c for c in (reader.fieldnames or []) if c and c.strip() and c != "timestamps"]
        rows = [[(row.get(c) or "").strip() for c in columns] for row in reader]
    rows = [r for r in rows if any(r)]
    if dry or target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        writer.writerows(rows)


def old_audio_choice(folder: Path) -> str | None:
    """The file v1 would have used: the first .wav, else the first .mp3."""
    names = os.listdir(folder)
    for extension in (".wav", ".mp3"):
        for name in names:
            if name.endswith(extension):
                return name
    return None


def yaml_value(value) -> str:
    if isinstance(value, str):
        if value.replace("-", "").isdigit():
            return value
        return "'" + value.replace("'", "''") + "'"
    return str(value)


def videos_yaml(videos: list[dict], audio: str | None) -> str:
    out = ["# Videos to make from this recitation (see README.md for every option).",
           "# An empty list makes one video of the whole recitation."]
    if audio:
        out.append(f"audio: {yaml_value(audio)}")
    if not videos:
        out.append("videos: []")
        return "\n".join(out) + "\n"
    out.append("videos:")
    for video in videos:
        keys = [k for k in video if not k.startswith("_")]
        out.append(f"  - verses: {yaml_value(video['verses'])}")
        for key in keys:
            if key != "verses":
                out.append(f"    {key}: {yaml_value(video[key])}")
    return "\n".join(out) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-clips", action="store_true", help="don't link background clips")
    args = parser.parse_args()
    dry = args.dry_run

    old_root = V1 / "assets" / "surahs"
    new_root = V2 / "assets" / "surahs"
    raw_presets = parse_presets(V1 / "app" / "presets.py")
    print(f"{sum(map(len, raw_presets.values()))} presets for {len(raw_presets)} folders")
    # Windows paths are case-insensitive, so v1 found 'Shamsul Haque' in 'Shamsul haQue'.
    presets: dict[str, list[dict]] = defaultdict(list)
    for key, videos in raw_presets.items():
        presets[key.lower()] += videos
    # This preset's folder was renamed after the preset was written.
    for video in presets.pop("umair shamim/al-hijr (15.30-35)", []):
        presets["umair shamim/al-hijr (15.26-35)"].append(video)

    folders = sorted(p for p in old_root.glob("*/*") if p.is_dir())
    seen = set()
    for folder in folders:
        relative = folder.relative_to(old_root).as_posix()
        seen.add(relative.lower())
        target = new_root / relative
        for source in folder.rglob("*"):
            if not source.is_file():
                continue
            rel = source.relative_to(folder)
            if any(part.lower() in SKIP_DIRS for part in rel.parts[:-1]):
                continue
            if source.suffix.lower() in SKIP_EXTENSIONS:
                continue
            if source.name == "chapter.csv" and len(rel.parts) == 1:
                convert_chapter_csv(source, target / rel, dry)
            else:
                link_or_copy(source, target / rel, dry)

        audio = old_audio_choice(folder)
        default = "audio.wav" if (folder / "audio.wav").exists() else (
            "audio.mp3" if (folder / "audio.mp3").exists() else audio)
        explicit_audio = audio if audio != default else None
        if not dry:
            (target / "videos.yaml").write_text(
                videos_yaml(presets.get(relative.lower(), []), explicit_audio), encoding="utf-8")

    missing = sorted(set(presets) - seen)
    for relative in missing:
        print(f"  warning: presets point at a missing folder: {relative} "
              f"({', '.join(v['_preset'] for v in presets[relative])})")
    print(f"{len(folders)} recitation folders migrated")

    for source in (V1 / "assets" / "fonts").glob("*"):
        if source.is_file():
            link_or_copy(source, V2 / "assets" / "fonts" / source.name, dry)
    print("fonts copied")

    if not args.skip_clips:
        count = 0
        for source in (V1 / "assets" / "background_clips").rglob("*"):
            if source.is_file():
                rel = source.relative_to(V1 / "assets" / "background_clips")
                link_or_copy(source, V2 / "assets" / "background_clips" / rel, dry)
                count += 1
        print(f"{count} background clips linked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
