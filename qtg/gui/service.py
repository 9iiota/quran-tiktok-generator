"""Everything the GUI can do, as plain Python (no web code here).

The GUI uses the same building blocks as the command line (pipeline.prepare,
render, the random history...), so both always behave the same way.
"""

from __future__ import annotations

import csv
import dataclasses
import queue
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

from .. import config, pipeline, randomizer, timecode
from ..ffmpeg import ffmpeg
from ..library import (ARABIC_COLUMN, LINES_FILE, TIMING_KEYS, VERSE_COLUMN, VIDEOS_FILE,
                       Library, Recitation, VideoSpec, parse_verses)
from ..timeline import check_alignment


class UserError(ValueError):
    """A problem to show the user as-is (bad input, missing files...)."""


# --------------------------------------------------------------------------
# Library
# --------------------------------------------------------------------------


def recitation_id(settings: config.Settings, recitation: Recitation) -> str:
    return recitation.folder.relative_to(settings.recitations_dir).as_posix()


def get_recitation(settings: config.Settings, rid: str) -> Recitation:
    folder = (settings.recitations_dir / rid).resolve()
    if settings.recitations_dir.resolve() not in folder.parents or not folder.is_dir():
        raise UserError(f"Unknown recitation: {rid}")
    return Recitation(folder)


def video_info(settings: config.Settings, recitation: Recitation, spec: VideoSpec,
               index: int, history: randomizer.History, account: str) -> dict:
    key = randomizer.video_key(recitation, spec, settings.recitations_dir)
    return {
        "index": index,
        "label": spec.verses_label,
        "name": spec.name,
        "first": spec.first_verse,
        "last": spec.last_verse,
        "key": key,
        "count": history.count(account, key),
        "never": history.is_never(key),
        "background": spec.background.name if spec.background else None,
        "continuous": spec.cut_on_lines is False,
        "timing": spec.timing,
    }


def library(settings: config.Settings, account: str) -> list[dict]:
    history = randomizer.History(settings.history_file)
    result = []
    for recitation in Library(settings.recitations_dir).recitations():
        item = {
            "id": recitation_id(settings, recitation),
            "reciter": recitation.reciter,
            "folder": recitation.folder.name,
            "surah": recitation.chapter.name,
            "arabic_name": recitation.chapter.arabic,
            "chapter": recitation.chapter.number,
            "has_lines": recitation.lines_path.is_file(),
            "has_markers": recitation.has_markers,
            "ready": recitation.is_ready,
            "videos": [],
            "problem": None,
        }
        try:
            item["videos"] = [video_info(settings, recitation, spec, i, history, account)
                              for i, spec in enumerate(recitation.videos)]
        except Exception as error:  # noqa: BLE001 - shown next to the recitation
            item["problem"] = str(error)
        result.append(item)
    return result


def recitation_detail(settings: config.Settings, rid: str) -> dict:
    recitation = get_recitation(settings, rid)
    detail: dict[str, Any] = {
        "id": rid,
        "reciter": recitation.reciter,
        "folder": recitation.folder.name,
        "surah": recitation.chapter.name,
        "chapter": recitation.chapter.number,
        "folder_verses": recitation.folder_verses,
        "has_lines": recitation.lines_path.is_file(),
        "has_markers": recitation.has_markers,
        "languages": [],
        "rows": [],
        "markers": [],
        "alignment": None,
        "videos_file": videos_file(recitation),
        "problem": None,
    }
    try:
        detail["audio"] = recitation.audio_path.name
    except FileNotFoundError as error:
        detail["audio"] = None
        detail["problem"] = str(error)
    detail["old_arabic"] = 0
    detail["missing_languages"] = []
    if detail["has_lines"]:
        detail["languages"], detail["rows"] = read_rows(recitation.lines_path)
        detail["missing_languages"] = [l for l in settings.languages if l not in detail["languages"]]
        try:  # how many lines still use the older Arabic spelling
            detail["old_arabic"] = sum(p.outdated for p in pipeline.arabic_proposals(settings, recitation))
        except Exception:  # noqa: BLE001 - offline or verse numbers missing: just don't offer it
            detail["old_arabic"] = 0
    if recitation.has_markers:
        try:
            boundaries = recitation.boundaries
            detail["markers"] = [{"start": b.start, "gap": b.gap_start,
                                  "label": timecode.format(b.start)} for b in boundaries]
            if detail["has_lines"]:
                try:
                    detail["alignment"] = check_alignment(recitation.lines, boundaries)
                except ValueError as error:
                    detail["alignment"] = str(error)
        except (ValueError, FileNotFoundError) as error:
            detail["problem"] = str(error)
    return detail


# --------------------------------------------------------------------------
# Editing chapter.csv (raw rows, so nothing the user typed is lost)
# --------------------------------------------------------------------------


def read_rows(path: Path) -> tuple[list[str], list[dict]]:
    with open(path, encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        columns = [c.strip() for c in (reader.fieldnames or [])]
        languages = [c for c in columns if c not in ("", VERSE_COLUMN, ARABIC_COLUMN, "timestamps")]
        rows = []
        for row in reader:
            row = {(k or "").strip(): (v or "").strip() for k, v in row.items()}
            if not any(row.get(c, "") for c in [VERSE_COLUMN, ARABIC_COLUMN, *languages]):
                continue
            rows.append({"verse": row.get(VERSE_COLUMN, ""), "ar": row.get(ARABIC_COLUMN, ""),
                         "translations": {lang: row.get(lang, "") for lang in languages}})
    return languages, rows


def save_rows(settings: config.Settings, rid: str, languages: list[str], rows: list[dict]) -> dict:
    recitation = get_recitation(settings, rid)
    path = recitation.lines_path
    backup = path.read_bytes() if path.is_file() else None
    with open(path, "w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([VERSE_COLUMN, ARABIC_COLUMN, *languages])
        for row in rows:
            translations = row.get("translations", {})
            writer.writerow([str(row.get("verse", "")).strip(), str(row.get("ar", "")).strip(),
                             *(str(translations.get(lang, "")).strip() for lang in languages)])
    recitation.reload()
    try:
        recitation.lines  # validate: verse numbers etc.
    except ValueError as error:
        from ..library import NeedsNumbering

        if not isinstance(error, NeedsNumbering):
            if backup is not None:
                path.write_bytes(backup)
            raise UserError(f"Not saved: {error}") from None
    return recitation_detail(settings, rid)


def number_rows(settings: config.Settings, rid: str) -> dict:
    recitation = get_recitation(settings, rid)
    message = pipeline.number_verses(settings, recitation)
    return {"message": message, "detail": recitation_detail(settings, rid)}


def arabic_proposals(settings: config.Settings, rid: str) -> dict:
    """Suggested current Arabic per line; the GUI shows them for review before saving."""
    from ..arabic_update import summary

    recitation = get_recitation(settings, rid)
    pipeline.ensure_numbered(settings, recitation)
    proposals = pipeline.arabic_proposals(settings, recitation)
    from ..arabic_update import word_diff

    items = []
    for p in proposals:
        old_words, new_words = word_diff(p.old, p.new)
        items.append({"number": p.number, "old": p.old, "new": p.new, "score": p.score,
                      "status": p.status, "old_words": old_words, "new_words": new_words})
    return {"proposals": items, "summary": summary(proposals)}


def apply_arabic(settings: config.Settings, rid: str) -> dict:
    """Replace the Arabic of every line with the current text (old file kept as .bak)."""
    recitation = get_recitation(settings, rid)
    pipeline.ensure_numbered(settings, recitation)
    changed = pipeline.apply_arabic(recitation, pipeline.arabic_proposals(settings, recitation))
    return {"changed": changed, "detail": recitation_detail(settings, rid)}


def old_arabic_overview(settings: config.Settings) -> dict:
    """Every recitation that still has lines in the older Arabic spelling."""
    from ..arabic_update import summary

    found, problems = [], []
    for recitation in Library(settings.recitations_dir).recitations():
        if not recitation.lines_path.is_file():
            continue
        try:
            counts = summary(pipeline.arabic_proposals(settings, recitation))
        except (ValueError, ConnectionError) as error:  # e.g. no verse numbers yet
            problems.append({"id": recitation_id(settings, recitation), "title": recitation.title,
                             "problem": str(error)})
            continue
        if counts["outdated"]:
            found.append({"id": recitation_id(settings, recitation), "title": recitation.title,
                          "reciter": recitation.reciter, "folder": recitation.folder.name,
                          "outdated": counts["outdated"], "check": counts["check"],
                          "lines": sum(counts[k] for k in ("same", "updated", "check"))})
    return {"recitations": found, "problems": problems}


def update_all_arabic(settings: config.Settings, rids: list[str]) -> dict:
    """Update the Arabic of every given recitation (each keeps a chapter.csv.bak)."""
    results = []
    for rid in rids:
        try:
            result = apply_arabic(settings, rid)
            results.append({"id": rid, "changed": result["changed"]})
        except (UserError, ValueError, ConnectionError) as error:
            results.append({"id": rid, "changed": 0, "problem": str(error)})
    return {"results": results, "changed": sum(r["changed"] for r in results),
            "updated": sum(1 for r in results if r["changed"])}


def add_translation(settings: config.Settings, rid: str, language: str) -> dict:
    if language not in settings.languages:
        raise UserError(f"'{language}' is not listed under 'languages' in settings.yaml")
    recitation = get_recitation(settings, rid)
    message = pipeline.ensure_translation(settings, recitation, language) or f"'{language}' is already there"
    return {"message": message, "detail": recitation_detail(settings, rid)}


def init_folder(settings: config.Settings, rid: str) -> dict:
    recitation = get_recitation(settings, rid)
    messages = pipeline.init_recitation(settings, recitation)
    return {"messages": messages, "detail": recitation_detail(settings, rid)}


# --------------------------------------------------------------------------
# Editing videos.yaml
# --------------------------------------------------------------------------

VIDEO_FIELDS = ("verses", "name", *TIMING_KEYS, "start_line", "end_line", "cut_on_lines",
                "background", "background_start", "background_x", "background_y")
TOP_FIELDS = ("reciter", "audio", "chapter", "cut_on_lines", *TIMING_KEYS)


def videos_file(recitation: Recitation) -> dict:
    """videos.yaml as editable data (top-level options + the video list)."""
    data = recitation.config
    videos = []
    for entry in data.get("videos") or []:
        if not isinstance(entry, dict):
            entry = {"verses": entry}
        videos.append({k: entry[k] for k in VIDEO_FIELDS if k in entry})
    return {"top": {k: data[k] for k in TOP_FIELDS if k in data}, "videos": videos}


def _clean(value):
    if isinstance(value, str):
        value = value.strip()
        if value == "":
            return None
        for kind in (int, float):
            try:
                return kind(value)
            except ValueError:
                pass
    return value


def save_videos(settings: config.Settings, rid: str, top: dict, videos: list[dict]) -> dict:
    recitation = get_recitation(settings, rid)
    data: dict[str, Any] = {}
    for key in TOP_FIELDS:
        value = _clean(top.get(key))
        if value is not None:
            data[key] = value
    entries = []
    for index, video in enumerate(videos, start=1):
        entry = {}
        for key in VIDEO_FIELDS:
            value = video.get(key)
            value = str(value).strip() if key in ("verses", "name", "background") and value is not None \
                else _clean(value)
            if value not in (None, ""):
                entry[key] = value
        if "verses" not in entry:
            raise UserError(f"Video {index} needs verses (e.g. 5 or 5-9)")
        parse_verses(entry["verses"])  # raises a clear error for typos
        entries.append(entry)
    data["videos"] = entries

    path = recitation.videos_path
    backup = path.read_text(encoding="utf-8") if path.is_file() else None
    text = ("# Videos to make from this recitation (see README.md for every option).\n"
            "# Saved by the GUI. An empty list makes one video of the whole recitation.\n")
    text += yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    path.write_text(text, encoding="utf-8")
    try:
        Recitation(recitation.folder).videos  # validate
    except Exception as error:  # noqa: BLE001
        if backup is None:
            path.unlink()
        else:
            path.write_text(backup, encoding="utf-8")
        raise UserError(f"Not saved: {error}") from None
    return recitation_detail(settings, rid)


# --------------------------------------------------------------------------
# Making videos (background jobs with progress)
# --------------------------------------------------------------------------


@dataclass
class Job:
    id: str
    title: str
    params: dict
    status: str = "queued"  # queued, running, done, failed, stopped, cancelled
    cancel_requested: bool = False
    stage: str = "Waiting"
    progress: float = 0.0
    log: list[str] = field(default_factory=list)
    error: Optional[str] = None
    video: Optional[str] = None  # path relative to the output folder
    caption: Optional[str] = None
    random_key: Optional[str] = None  # set for --random picks that should count
    count_key: Optional[str] = None  # the random-history key, if --random could pick it
    started: float = 0.0
    finished: float = 0.0
    output: Optional[str] = None  # where the video is being written

    def to_json(self) -> dict:
        data = dataclasses.asdict(self)
        data["log"] = self.log[-30:]
        return data


class JobCancelled(Exception):
    """Raised inside the render to stop a video the user cancelled."""


def _progress_logger(job: Job):
    """A proglog logger turning MoviePy's progress bars into job.progress.

    It also stops a cancelled video: at the next video frame, because MoviePy
    closes its video writer (ffmpeg) cleanly when interrupted there, unlike the
    short audio step before it.
    """
    import proglog

    class Logger(proglog.ProgressBarLogger):
        def bars_callback(self, bar, attr, value, old_value=None):
            if attr != "index":
                return
            if job.cancel_requested and bar == "t":
                raise JobCancelled()
            total = self.bars[bar].get("total") or 1
            fraction = min(value / total, 1.0)
            if bar == "chunk":  # audio
                job.stage, job.progress = "Encoding audio", 0.15 + 0.05 * fraction
            elif bar == "t":  # video frames
                job.stage, job.progress = "Encoding video", 0.2 + 0.75 * fraction

    return Logger()


class JobRunner:
    """Runs one video at a time in the background; the GUI polls the jobs."""

    def __init__(self, settings: config.Settings):
        self.settings = settings
        self.jobs: dict[str, Job] = {}
        self.order: list[str] = []
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()

    def submit(self, params: dict) -> Job:
        recitation, spec, random_key = resolve_make(self.settings, params)
        title = f"{recitation.chapter.name} {spec.verses_label} · {recitation.reciter}"
        if params.get("plan"):
            title += " · same footage"
        elif params.get("background"):
            background = one_off_background(params)
            params = {**params, "background": str(background)}
            title += f" · {background.name}"
        job = Job(id=uuid.uuid4().hex[:10], title=title, params=params, random_key=random_key,
                  count_key=random_key or listed_key(self.settings, recitation, spec))
        job.params = {**params, "rid": recitation_id(self.settings, recitation),
                      "first": spec.first_verse, "last": spec.last_verse, "name": spec.name,
                      "random": False}  # 'again' re-makes this exact pick
        self.jobs[job.id] = job
        self.order.append(job.id)
        self._queue.put(job.id)
        return job

    def cancel(self, job_id: str) -> Job:
        """Cancel a waiting video, or stop a running one at its next frame."""
        job = self.jobs.get(job_id)
        if job is None:
            raise UserError("Unknown job")
        if job.status in ("queued", "running"):
            job.cancel_requested = True
            if job.status == "queued":
                job.status, job.stage, job.finished = "cancelled", "Cancelled", time.time()
            else:
                job.stage = "Cancelling…"
        return job

    def _work(self) -> None:
        while True:
            job = self.jobs[self._queue.get()]
            if job.status == "cancelled":  # cancelled while it was waiting
                continue
            job.status, job.started = "running", time.time()
            try:
                self._run(job)
                job.status = "done" if job.video else "stopped"
            except JobCancelled:
                job.status, job.stage, job.video = "cancelled", "Cancelled", None
                remove_partial_files(job)
            except Exception as error:  # noqa: BLE001 - reported in the GUI
                if job.cancel_requested:
                    job.status, job.stage = "cancelled", "Cancelled"
                    remove_partial_files(job)
                else:
                    job.status, job.error = "failed", str(error) or error.__class__.__name__
                    job.log.append(traceback.format_exc(limit=3))
            job.finished = time.time()

    def _run(self, job: Job) -> None:
        from ..cli import shorten_metadata
        from ..render import RenderJob, render

        settings, params = self.settings, job.params
        recitation = get_recitation(settings, params["rid"])
        spec = find_spec(recitation, params["first"], params["last"], params.get("name"))
        account = settings.account(params.get("account"))
        if params.get("continuous"):
            spec = dataclasses.replace(spec, cut_on_lines=False)
        if params.get("background") and not params.get("plan"):
            spec = dataclasses.replace(spec, background=one_off_background(params),
                                       background_start=float(params.get("background_start") or 0),
                                       background_x=None, background_y=None)

        job.stage = "Checking files"
        ready, messages = pipeline.ensure_ready(settings, recitation)
        job.log += messages
        if not ready:
            job.error = messages[-1] if messages else "This recitation isn't ready yet"
            return

        job.stage, job.progress = "Planning", 0.03
        plan_file = None
        if params.get("plan"):  # remake with the footage of an earlier video
            plan_file = output_path(settings, params["plan"]).with_suffix(".plan.json")
            if not plan_file.is_file():
                raise UserError(f"The footage plan of that video is gone: {plan_file.name}")
        try:
            prepared = pipeline.prepare(settings, recitation, spec, account, seed=params.get("seed"),
                                        plan_file=plan_file, log=job.log.append)
        except ValueError as error:
            if plan_file and "plan has" in str(error):
                raise UserError("The lines of this recitation changed since that video was made "
                                "(lines added or removed), so its footage no longer fits. "
                                "Make it with new footage instead.") from None
            raise
        job.log.append(f"{len(prepared.timeline.segments)} lines, "
                       f"{prepared.timeline.duration:.1f}s")
        prepared.output.parent.mkdir(parents=True, exist_ok=True)
        prepared.plan.made = pipeline.made_info(
            settings, recitation, spec, account, continuous=bool(params.get("continuous")),
            preview=bool(params.get("preview")), keep_duration=bool(params.get("keep_duration")))
        prepared.plan.save(prepared.output.with_suffix(".plan.json"))

        job.output = str(prepared.output)  # so a cancel can clean up after itself
        if job.cancel_requested:
            raise JobCancelled()
        job.stage, job.progress = "Rendering text", 0.08
        render(RenderJob(account=account, timeline=prepared.timeline, plan=prepared.plan,
                         audio_path=recitation.audio_path, chapter=recitation.chapter.number,
                         reciter=recitation.display_reciter, root=settings.root,
                         output=prepared.output, preview=bool(params.get("preview")),
                         logger=_progress_logger(job)),
               pipeline.clip_probe(settings))

        job.stage, job.progress = "Finishing", 0.97
        if not params.get("keep_duration") and shorten_metadata(account, prepared.output):
            job.log.append(f"Header duration set to {account.video.metadata_duration:g}s")
        save_last_make(settings, recitation, spec, params)
        job.video = prepared.output.relative_to(settings.output_dir).as_posix()
        job.caption = caption_for(settings, prepared.output)
        job.stage, job.progress = "Done", 1.0


def remove_partial_files(job: Job) -> None:
    """Delete what a cancelled render left: the half-written video, its plan
    and MoviePy's temporary audio file."""
    if not job.output:
        return
    video = Path(job.output)
    for path in (video, video.with_suffix(".plan.json"),
                 video.with_name(video.stem + ".temp-audio.m4a")):
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            job.log.append(f"Could not remove {path.name}: {error}")


def one_off_background(params: dict) -> Path:
    """A background video chosen for this one render only (not saved in videos.yaml)."""
    path = Path(str(params["background"]).strip().strip('"')).expanduser()
    if not path.is_file():
        raise UserError(f"Background video not found: {path}")
    try:
        if float(params.get("background_start") or 0) < 0:
            raise ValueError
    except ValueError:
        raise UserError("Background start must be a number of seconds, 0 or more") from None
    return path.resolve()


def fits_background(settings: config.Settings, pool: list, params: dict) -> list:
    """The random candidates short enough for a one-off background video."""
    background = one_off_background(params)
    probe = pipeline.clip_probe(settings)
    available = probe(background).duration - float(params.get("background_start") or 0)
    probe.save()
    account = settings.account(params.get("account"))
    fitting = []
    for candidate in pool:
        try:
            if pipeline.video_duration(candidate.recitation, candidate.spec, account) <= available:
                fitting.append(candidate)
        except Exception:  # noqa: BLE001 - a video that can't be timed isn't a candidate
            continue
    if not fitting:
        raise UserError(f"No finished video is short enough for {background.name} "
                        f"({max(available, 0):.0f}s from the start second)")
    return fitting


# ------------------------------------------------------------------ clip folders

def clip_folder_paths(settings: config.Settings) -> dict[str, dict]:
    """{id: {path, accounts}} of every clip folder: the folders in
    assets/background_clips and any other folder an account uses."""
    from ..clip_lengths import folders as used_folders

    found: dict[Path, list[str]] = {}
    root = settings.root / "assets" / "background_clips"
    if root.is_dir():
        for path in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if path.is_dir() and not path.name.startswith(("_", ".")):
                found.setdefault(path.resolve(), [])
    for item in used_folders(settings):
        found.setdefault(item["path"].resolve(), []).extend(item["accounts"])
    result = {}
    for path, accounts in found.items():
        try:
            key = path.relative_to(settings.root.resolve()).as_posix()
        except ValueError:
            key = path.as_posix()
        result[key] = {"path": path, "accounts": accounts}
    return result


def clip_folder(settings: config.Settings, folder_id: str) -> Path:
    known = clip_folder_paths(settings)
    if folder_id not in known:
        raise UserError(f"Unknown clip folder: {folder_id}")
    path = known[folder_id]["path"]
    if not path.is_dir():
        raise UserError(f"{path} doesn't exist")
    return path


def clip_folders(settings: config.Settings) -> list[dict]:
    from ..background import all_clips, disabled_clips

    result = []
    for key, item in clip_folder_paths(settings).items():
        path = item["path"]
        clips = all_clips(path) if path.is_dir() else []
        disabled = disabled_clips(path) if path.is_dir() else set()
        result.append({"id": key, "name": path.name, "accounts": item["accounts"], "total": len(clips),
                       "disabled": sum(1 for c in clips if c.name.lower() in disabled),
                       "missing": not path.is_dir()})
    return result


def clip_folder_detail(settings: config.Settings, folder_id: str) -> dict:
    from ..background import all_clips, disabled_clips

    path = clip_folder(settings, folder_id)
    probe = pipeline.clip_probe(settings)
    disabled = disabled_clips(path)
    clips = [{"name": c.name, "disabled": c.name.lower() in disabled, "duration": probe.cached_duration(c)}
             for c in all_clips(path)]
    return {"id": folder_id, "name": path.name, "path": str(path), "clips": clips}


def set_clips_disabled(settings: config.Settings, folder_id: str, names: list[str], disabled: bool) -> dict:
    from ..background import all_clips, disabled_clips, set_disabled_clips

    path = clip_folder(settings, folder_id)
    existing = {c.name.lower(): c.name for c in all_clips(path)}
    wanted = {n.lower() for n in names}
    unknown = wanted - set(existing)
    if unknown:
        raise UserError(f"Not in this folder: {', '.join(sorted(unknown))}")
    current = {n for n in disabled_clips(path) if n in existing}  # forget deleted files
    names_now = (current | wanted) if disabled else (current - wanted)
    enabled_left = len(existing) - len(names_now)
    if disabled and enabled_left == 0:
        raise UserError("That would disable every clip in this folder: at least one has to stay")
    set_disabled_clips(path, {existing[n] for n in names_now})
    return clip_folder_detail(settings, folder_id)


def clip_file(settings: config.Settings, folder_id: str, name: str) -> Path:
    from ..background import VIDEO_EXTENSIONS

    path = clip_folder(settings, folder_id) / name
    if Path(name).name != name or path.suffix.lower() not in VIDEO_EXTENSIONS or not path.is_file():
        raise UserError(f"No clip {name}")
    return path


_thumb_slots = threading.BoundedSemaphore(3)  # ffmpeg thumbnails at once
_thumb_locks: dict[str, threading.Lock] = {}
_thumb_guard = threading.Lock()


def clip_thumb(settings: config.Settings, folder_id: str, name: str) -> Path:
    """A small still (JPEG) of a clip, made once with ffmpeg and cached."""
    import hashlib
    import subprocess

    path = clip_file(settings, folder_id, name)
    stat = path.stat()
    key = hashlib.sha1(f"{path.resolve()}|{stat.st_size}|{stat.st_mtime}".encode("utf-8")).hexdigest()[:16]
    target = settings.cache_dir / "clip-thumbs" / f"{key}.jpg"
    if target.is_file():
        return target
    with _thumb_guard:
        lock = _thumb_locks.setdefault(key, threading.Lock())
    with lock, _thumb_slots:
        if target.is_file():
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.stem + ".tmp.jpg")
        for at in ("0.5", "0"):  # a clip shorter than half a second: its first frame
            result = subprocess.run(
                [ffmpeg(), "-v", "error", "-y", "-ss", at, "-i", str(path), "-frames:v", "1",
                 "-vf", "scale=320:-2", "-q:v", "5", str(temp)],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            if result.returncode == 0 and temp.is_file() and temp.stat().st_size:
                temp.replace(target)
                return target
        temp.unlink(missing_ok=True)
        raise UserError(f"No thumbnail for {name}: {result.stderr.strip()[-200:]}")


RECITATION_FILES = {"folder": None, "lines": "chapter.csv", "videos": "videos.yaml"}


def open_recitation(settings: config.Settings, rid: str, what: str = "folder") -> str:
    """Open a recitation's folder in Explorer, or one of its files in its own app."""
    import os

    recitation = get_recitation(settings, rid)
    if what == "folder":
        target = recitation.folder
    elif what == "audio":
        target = recitation.audio_path
    elif what == "markers":
        target = next((recitation.folder / n for n in ("Markers.csv", "timestamps.csv")
                       if (recitation.folder / n).is_file()), None)
        if target is None:
            raise UserError("This recitation has no Markers.csv yet")
    elif what in RECITATION_FILES:
        target = recitation.folder / RECITATION_FILES[what]
        if not target.is_file():
            raise UserError(f"{target.name} doesn't exist yet")
    else:
        raise UserError(f"Can't open '{what}'")
    os.startfile(target)  # noqa: S606 - a local file or folder
    return str(target)


# ------------------------------------------------------------------ text preview

_sample_cache: dict = {}


def sample_lines(settings: config.Settings, language: str) -> list[dict]:
    """Every line in the library (for the text preview), longest Arabic first."""
    key = (str(settings.recitations_dir), language)
    if key in _sample_cache and time.time() - _sample_cache[key][0] < 300:
        return _sample_cache[key][1]
    result = []
    for recitation in Library(settings.recitations_dir).recitations():
        try:
            lines = recitation.lines
        except Exception:  # noqa: BLE001 - unfinished folders just have no samples
            continue
        for line in lines:
            if line.arabic:
                result.append({"rid": recitation_id(settings, recitation), "arabic": line.arabic,
                               "translation": line.translations.get(language, ""),
                               "verse": f"{recitation.chapter.number}:{line.verse}",
                               "chapter": recitation.chapter.number, "verse_number": line.verse,
                               "reciter": recitation.display_reciter or recitation.reciter,
                               "line": line.number,
                               "where": f"{recitation.chapter.name} {line.verse} · {recitation.reciter}",
                               "search": "".join(ch for ch in f"{recitation.chapter.name} {recitation.reciter} "
                                                 f"{recitation.folder.name}".lower() if ch.isalnum())})
    result.sort(key=lambda r: len(r["arabic"]), reverse=True)
    _sample_cache[key] = (time.time(), result)
    return result


def match_samples(samples: list[dict], query: str) -> list[dict]:
    """Lines matching a search like "2:255", "maryam 93", "luhaidan kahf" or "93".

    "chapter:verse" (or chapter.verse) picks that verse; a bare number is a verse
    number; other words must all appear in the surah or reciter name.
    """
    import re

    def norm(text: str) -> str:
        return re.sub(r"[^a-z0-9]", "", text.lower())

    words = query.lower().replace(",", " ").split()
    result = samples
    for word in words:
        verse_ref = re.fullmatch(r"(\d+)[:.](\d+)", word)
        if verse_ref:
            chapter, verse = int(verse_ref.group(1)), int(verse_ref.group(2))
            result = [s for s in result if s["chapter"] == chapter and s["verse_number"] == verse]
        elif word.isdigit():
            result = [s for s in result if s["verse_number"] == int(word)]
        elif norm(word):
            result = [s for s in result if norm(word) in s["search"]]
    # in reading order: by recitation, then verse, then line
    return sorted(result, key=lambda s: (s["rid"], s["verse_number"], s["line"]))


def text_preview(settings: config.Settings, changes: dict, account_name: Optional[str],
                 pick: str = "longest", index: int = 0, query: str = "") -> tuple[Path, dict]:
    """A PNG of one frame with the (unsaved) text settings, and which line it shows."""
    import random as _random
    import tempfile

    from .. import settings_editor
    from ..background import find_clips
    from ..render import SampleLine, preview_frame

    draft = settings_editor.preview_settings(changes, settings, settings.file)
    account = draft.account(account_name)
    samples = sample_lines(settings, account.language)
    if not samples:
        sample = {"arabic": "بِسْمِ ٱللَّهِ ٱلرَّحْمَٰنِ ٱلرَّحِيمِ", "translation": "In the name of Allah, "
                  "the Entirely Merciful, the Especially Merciful.", "chapter": 1, "verse_number": 1,
                  "reciter": "Reciter", "where": "example"}
    matches = None
    if samples and query.strip():
        matches = match_samples(samples, query)
        if not matches:
            raise UserError(f"No line matches '{query.strip()}'")
        sample = matches[index % len(matches)]
    elif pick == "random":
        sample = _random.choice(samples)
    elif samples:  # the longest lines are the ones that don't fit
        sample = samples[min(max(index, 0), len(samples) - 1)]
    label = account.text.verse_number_format.format(chapter=sample["chapter"], verse=sample["verse_number"])
    clips = []
    try:
        clips = find_clips(account.clips)
    except Exception:  # noqa: BLE001 - no footage: a plain background
        pass
    background = _random.choice(clips) if clips else None
    output = Path(tempfile.gettempdir()) / f"qtg-text-preview-{uuid.uuid4().hex[:8]}.png"
    preview_frame(account, SampleLine(sample["arabic"], sample["translation"], label, sample["reciter"]),
                  output, background)
    return output, {"where": sample["where"], "count": len(samples),
                    "matches": len(matches) if matches is not None else None}


def resolve_make(settings: config.Settings, params: dict) -> tuple[Recitation, VideoSpec, Optional[str]]:
    """Which video to make: a random pick, or a recitation + video/verses."""
    if params.get("random"):
        account = settings.account(params.get("account")).name
        words = (params.get("words") or "").split()
        pool = randomizer.candidates(Library(settings.recitations_dir).find(words),
                                     settings.recitations_dir)
        if not pool:
            raise UserError("No finished videos match" + (f": {' '.join(words)}" if words else ""))
        if params.get("background"):
            pool = fits_background(settings, pool, params)
        history = randomizer.History(settings.history_file)
        if params.get("no_track"):
            import random as _random

            allowed = randomizer.allowed(pool, history)  # "never pick" still applies
            if not allowed:
                raise UserError("Every matching video is set to 'never pick'")
            choice = _random.choice(allowed)
            return choice.recitation, choice.spec, None
        choice = randomizer.pick(pool, history, account,
                                 repeat_chance=settings.random_repeat_chance / 100)
        return choice.recitation, choice.spec, choice.key

    recitation = get_recitation(settings, params["rid"])
    if params.get("verses"):
        first, last = parse_verses(params["verses"])
        return recitation, find_spec(recitation, first, last, params.get("name")), None
    if "first" in params:
        return recitation, find_spec(recitation, params["first"], params["last"],
                                     params.get("name")), None
    specs = recitation.videos
    index = int(params.get("video", 0))
    if not 0 <= index < len(specs):
        raise UserError("Pick a video")
    return recitation, specs[index], None


def find_spec(recitation: Recitation, first: int, last: int, name: Optional[str]) -> VideoSpec:
    for spec in recitation.videos:
        if (spec.first_verse, spec.last_verse, spec.name) == (first, last, name):
            return spec
    folder_timing = {k: recitation.config[k] for k in TIMING_KEYS if k in recitation.config}
    return VideoSpec(first, last, timing=folder_timing,
                     cut_on_lines=recitation.config.get("cut_on_lines"))


def listed_key(settings: config.Settings, recitation: Recitation, spec: VideoSpec) -> Optional[str]:
    identity = (spec.first_verse, spec.last_verse, spec.name)
    if any((s.first_verse, s.last_verse, s.name) == identity for s in recitation.videos):
        return randomizer.video_key(recitation, spec, settings.recitations_dir)
    return None


def save_last_make(settings: config.Settings, recitation: Recitation, spec: VideoSpec,
                   params: dict) -> None:
    """Shares 'make --again' with the command line."""
    import json

    from ..cli import LAST_MAKE_FILE

    data = {"folder": recitation_id(settings, recitation),
            "videos": [{"first": spec.first_verse, "last": spec.last_verse, "name": spec.name}],
            "account": params.get("account"), "continuous": bool(params.get("continuous"))}
    try:
        settings.cache_dir.mkdir(parents=True, exist_ok=True)
        (settings.cache_dir / LAST_MAKE_FILE).write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError:
        pass


def caption_for(settings: config.Settings, video: Path) -> str:
    from ..caption import make_caption

    return make_caption(video, settings.upload.caption, settings.upload.caption_without_reciter)


# --------------------------------------------------------------------------
# Output videos and review actions
# --------------------------------------------------------------------------


def output_path(settings: config.Settings, relative: str) -> Path:
    path = (settings.output_dir / relative).resolve()
    if settings.output_dir.resolve() not in path.parents:
        raise UserError("That file is not in the output folder")
    return path


def recent_videos(settings: config.Settings, limit: int = 40) -> list[dict]:
    if not settings.output_dir.is_dir():
        return []
    videos = sorted((p for p in settings.output_dir.glob("*/*.mp4") if ".temp-audio" not in p.name),
                    key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    return [{"path": p.relative_to(settings.output_dir).as_posix(), "name": p.stem,
             "account": p.parent.name, "caption": caption_for(settings, p),
             "made": p.stat().st_mtime, "size": p.stat().st_size} for p in videos]


def made_video_info(settings: config.Settings, relative: str) -> dict:
    """How a video in output/ was made, so it can be made again.

    Newer videos store this in their .plan.json ("made"). For older ones it is
    worked out from the file name and the footage plan ("guessed").
    """
    from ..background import Plan
    from ..caption import parse_video_name
    from ..timeline import line_range

    video = output_path(settings, relative)
    plan_path = video.with_suffix(".plan.json")
    plan = Plan.load(plan_path) if plan_path.is_file() else None
    info: dict[str, Any] = {"path": relative, "has_plan": plan is not None, "source": "saved",
                            "problem": None}
    made = dict(plan.made) if plan and plan.made else None

    if made is None:
        info["source"] = "guessed"
        parsed = parse_video_name(video)
        if not parsed:
            info["problem"] = "Can't tell from this file name which recitation it is."
            return info
        first, last = parse_verses(parsed["verses"])
        reciter = (parsed["reciter"] or "Unknown").lower()
        chapter = int(parsed["chapter"])
        candidates = [r for r in Library(settings.recitations_dir).recitations()
                      if r.reciter.lower() == reciter and r.chapter.number == chapter
                      and (not r.folder_verses or r.folder_verses[0] <= first <= last <= r.folder_verses[1])]
        if not candidates:
            info["problem"] = f"No recitation of {parsed['surah']} by {parsed['reciter'] or 'Unknown'} found."
            return info
        recitation = candidates[0]
        same_verses = [s for s in recitation.videos if (s.first_verse, s.last_verse) == (first, last)]
        # Footage from the recitation's own folder means its "own background video" cut.
        folder = recitation.folder.resolve()
        first_clip = Path(plan.segments[0][0].clip) if plan and plan.segments and plan.segments[0] else None
        if first_clip is not None and not first_clip.is_absolute():
            first_clip = settings.root / first_clip
        own_background = bool(first_clip and folder in first_clip.resolve().parents)
        spec = next((s for s in same_verses if bool(s.background) == own_background), None) or \
            (same_verses[0] if same_verses else find_spec(recitation, first, last, None))
        continuous = False
        if plan and len(plan.segments) == 1 and not spec.background:
            try:
                start, end = line_range(recitation.lines, spec)
                continuous = end > start  # several lines but one piece of footage
            except Exception:  # noqa: BLE001
                pass
        account = video.parent.name if video.parent.name.lower() in settings.accounts else None
        made = {"recitation": recitation_id(settings, recitation), "first": first, "last": last,
                "name": spec.name, "account": account or settings.default_account,
                "continuous": continuous, "preview": False, "keep_duration": False}

    try:
        recitation = get_recitation(settings, made["recitation"])
    except UserError:
        info["problem"] = f"The recitation folder {made['recitation']} no longer exists."
        return info
    index = next((i for i, s in enumerate(recitation.videos)
                  if (s.first_verse, s.last_verse, s.name) == (made["first"], made["last"], made["name"])), None)
    label = str(made["first"]) if made["first"] == made["last"] else f"{made['first']}-{made['last']}"
    # Only videos listed in videos.yaml can come up at random, so only they can be excluded.
    key = randomizer.video_key(recitation, recitation.videos[index], settings.recitations_dir) \
        if index is not None else None
    info.update(made=made, rid=made["recitation"], reciter=recitation.reciter, video_index=index,
                verses=label, title=f"{recitation.chapter.name} {label} · {recitation.reciter}",
                random_key=key, never=bool(key) and randomizer.History(settings.history_file).is_never(key))
    return info


def account_for(settings: config.Settings, video: Path, account: Optional[str]) -> config.Account:
    if account:
        return settings.account(account)
    if video.parent.name.lower() in settings.accounts:
        return settings.account(video.parent.name)
    return settings.account(None)


def upload_video(settings: config.Settings, relative: str, account: Optional[str]) -> dict:
    from .. import upload

    video = output_path(settings, relative)
    acc = account_for(settings, video, account)
    profile = upload.open_upload_page(settings.upload, acc, video)
    caption = upload.copy_caption(settings.upload, video)
    return {"profile": profile.name, "caption": caption}


def delete_video(settings: config.Settings, relative: str) -> None:
    video = output_path(settings, relative)
    for path in (video, video.with_suffix(".plan.json")):
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            raise UserError(f"Could not delete {path.name}: {error}") from None


def show_in_folder(settings: config.Settings, relative: str) -> None:
    from .. import upload

    upload.show_in_explorer(output_path(settings, relative))


# --------------------------------------------------------------------------
# GUI preferences (account, theme, volume...), kept in a file: the app window
# starts on a different port each time, so browser storage would be lost.
# --------------------------------------------------------------------------

PREFS_FILE = "gui_prefs.json"


def load_prefs(settings: config.Settings) -> dict:
    import json

    path = settings.root / PREFS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_prefs(settings: config.Settings, changes: dict) -> dict:
    import json

    prefs = {**load_prefs(settings), **changes}
    path = settings.root / PREFS_FILE
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(prefs, indent=1, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)
    return prefs


# --------------------------------------------------------------------------
# Random history
# --------------------------------------------------------------------------


def stats(settings: config.Settings, account: str) -> dict:
    library_ = Library(settings.recitations_dir)
    pool = randomizer.candidates(library_.recitations(), settings.recitations_dir)
    history = randomizer.History(settings.history_file)
    weights = randomizer.weights(pool, history, account, settings.random_repeat_chance / 100)
    total = sum(weights) or 1
    items = [{"key": c.key, "reciter": c.recitation.reciter, "surah": c.recitation.chapter.name,
              "chapter": c.recitation.chapter.number, "label": c.spec.verses_label,
              "name": c.spec.name, "count": history.count(account, c.key),
              "never": history.is_never(c.key),
              "chance": w / total} for c, w in zip(pool, weights)]
    buckets: dict[int, dict] = {}
    for item in items:
        if item["never"]:
            continue
        bucket = buckets.setdefault(item["count"], {"count": item["count"], "videos": 0, "chance": 0.0})
        bucket["videos"] += 1
        bucket["chance"] += item["chance"]
    recent = [{"account": a, "key": k} for a, k in reversed(history.recent) if a == account][:10]
    return {"account": account, "total": len(items), "made": sum(i["count"] for i in items),
            "never": sum(1 for i in items if i["count"] == 0 and not i["never"]),
            "excluded": sum(1 for i in items if i["never"]),
            "buckets": sorted(buckets.values(), key=lambda b: b["count"]),
            "items": items, "recent": recent}


def change_count(settings: config.Settings, account: str, key: str, delta: int) -> int:
    history = randomizer.History(settings.history_file)
    if delta > 0:
        for _ in range(delta):
            history.record(account, key)
    else:
        history.set(account, key, history.count(account, key) + delta)
    return history.count(account, key)


def set_never(settings: config.Settings, key: str, never: bool) -> bool:
    randomizer.History(settings.history_file).set_never(key, never)
    return never


def undo_count(settings: config.Settings) -> Optional[dict]:
    undone = randomizer.History(settings.history_file).undo()
    return {"account": undone[0], "key": undone[1]} if undone else None


def check_all(settings: config.Settings, rid: Optional[str] = None, text: bool = False) -> list[dict]:
    targets = ([get_recitation(settings, rid)] if rid
               else Library(settings.recitations_dir).recitations())
    reports = []
    for recitation in targets:
        report = pipeline.check(settings, recitation, check_text=text)
        reports.append({"id": recitation_id(settings, recitation), "title": recitation.title,
                        "errors": report.errors, "warnings": report.warnings,
                        "missing": report.missing})
    return reports


def new_recitation(settings: config.Settings, reciter: str, chapter: str, verses: str,
                   audio: Optional[Path]) -> dict:
    recitation = pipeline.new_recitation(settings, reciter, chapter, verses, audio)
    return recitation_detail(settings, recitation_id(settings, recitation))
