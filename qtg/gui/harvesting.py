"""The GUI side of 'harvest': analyzing a movie, previews and exporting clips.

One background job at a time (analyzing or exporting); the page polls it.
Previews are small 360p H.264 copies of a shot, made when the page first
shows them (any browser plays those, unlike the HEVC of many movie files).
"""

from __future__ import annotations

import dataclasses
import hashlib
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

import numpy as np

from .. import config, harvest
from ..ffmpeg import ffmpeg
from .service import UserError

CLIP_ROOT = Path("assets") / "background_clips"
TUNABLE = ("min_length", "max_length", "min_motion", "people_threshold", "detector_threshold")


class Cancelled(Exception):
    pass


@dataclasses.dataclass
class HarvestJob:
    id: str
    kind: str  # "analyze" or "export"
    movie: str
    status: str = "running"  # running, done, failed, cancelled
    stage: str = "Starting"
    progress: float = 0.0
    error: Optional[str] = None
    started: float = dataclasses.field(default_factory=time.time)
    finished: Optional[float] = None
    result: Optional[dict] = None
    cancel_requested: bool = False

    def to_json(self) -> dict:
        data = dataclasses.asdict(self)
        data["movie_name"] = Path(self.movie).stem
        return data


class HarvestManager:
    def __init__(self, settings: config.Settings):
        self.settings = settings
        self.job: Optional[HarvestJob] = None
        self.analyses: dict[str, harvest.Analysis] = {}
        self._lock = threading.Lock()
        self._previews = threading.BoundedSemaphore(2)  # ffmpeg previews at once
        self._preview_locks: dict[str, threading.Lock] = {}

    # -- what there is ---------------------------------------------------------

    def clip_root(self) -> Path:
        return self.settings.root / CLIP_ROOT

    def folders(self) -> list[dict]:
        root = self.clip_root()
        folders = []
        if root.is_dir():
            for path in sorted(root.iterdir(), key=lambda p: p.name.lower()):
                if path.is_dir() and not path.name.startswith(("_", ".")):
                    count = sum(1 for p in path.iterdir()
                                if p.suffix.lower() in harvest_video_extensions())
                    folders.append({"name": path.name, "clips": count})
        return folders

    def state(self) -> dict:
        defaults = self.settings.harvest
        default_folder = self.settings.account(None).clips[0]
        return {
            "job": self.job.to_json() if self.job else None,
            "folders": self.folders(),
            "default_folder": default_folder.name,
            "recent": harvest.analyzed_movies(self.settings.cache_dir)[:12],
            "defaults": {key: getattr(defaults, key) for key in TUNABLE},
            "aspect": self.aspect(),
        }

    def aspect(self) -> float:
        """Width / height of the videos made (all accounts share it in practice)."""
        width, height = self.settings.account(None).video.size
        return width / height

    def folder(self, name: str) -> Path:
        name = (name or "").strip()
        if not name or any(c in name for c in '\\/:*?"<>|') or name.startswith((".", "_")):
            raise UserError("Choose a clip folder (a plain name, e.g. anime)")
        return self.clip_root() / name

    # -- analyzing ---------------------------------------------------------------

    def movie_path(self, movie: str) -> Path:
        path = Path((movie or "").strip().strip('"'))
        if not path.is_file():
            raise UserError(f"Movie not found: {movie}")
        return path.resolve()

    def analyze(self, movie: str, reanalyze: bool = False) -> dict:
        path = self.movie_path(movie)
        if not reanalyze:
            found = self.analysis(path, required=False)
            if found is not None:
                return {"ready": True, "movie": str(path)}
        job = self._start("analyze", path)

        def work():
            started = time.time()

            def progress(done: int, total: int):
                if job.cancel_requested:
                    raise Cancelled()
                job.progress = done / max(total, done, 1)
                elapsed = time.time() - started
                left = elapsed / job.progress - elapsed if job.progress > 0.02 else None
                job.stage = "Analyzing" + (f" · about {format_minutes(left)} left" if left else "")

            job.stage = "Preparing"
            analysis = harvest.analyze(path, self.settings.harvest, self.settings.cache_dir,
                                       progress=progress, use_cache=not reanalyze,
                                       log=lambda message: setattr(job, "stage", message))
            self.analyses[str(path)] = analysis
            job.result = {"movie": str(path)}

        self._run(job, work)
        return {"ready": False, "job": job.to_json()}

    def analysis(self, movie: Path, required: bool = True) -> Optional[harvest.Analysis]:
        key = str(movie)
        if key not in self.analyses:
            found = harvest.cached(movie, self.settings.harvest, self.settings.cache_dir)
            if found is None:
                if required:
                    raise UserError(f"{movie.name} hasn't been analyzed yet")
                return None
            self.analyses[key] = found
        return self.analyses[key]

    def candidates(self, movie: str, tuning: dict) -> dict:
        path = self.movie_path(movie)
        analysis = self.analysis(path)
        values = {}
        for key in TUNABLE:
            if tuning.get(key) is not None:
                try:
                    values[key] = float(tuning[key])
                except (TypeError, ValueError):
                    raise UserError(f"{key} must be a number") from None
        settings = dataclasses.replace(self.settings.harvest, **values)
        selection = harvest.select(analysis, settings)
        shots = harvest.shot_ranges(analysis, settings)
        pieces = []
        per_second = analysis.fps / analysis.step
        for piece in selection.pieces:
            shot_start, shot_end = shots[piece.shot]
            first = int(piece.start * per_second)
            last = max(first + 1, int(piece.end * per_second))
            region_motion = ([round(float(v), 4) for v in
                              np.median(analysis.regions[first:last], axis=0)]
                             if len(analysis.regions) >= last else None)
            pieces.append({
                "id": f"{piece.shot}-{piece.start:.2f}", "start": round(piece.start, 3),
                "end": round(piece.end, 3), "shot": piece.shot,
                "shot_start": round(min(shot_start, piece.start), 3),
                "shot_end": round(max(shot_end, piece.end), 3),
                "regions": piece.regions, "motion": round(piece.motion, 4),
                "people": round(piece.people, 3), "region_motion": region_motion,
                "people_spans": harvest.people_spans(analysis, piece.start, piece.end,
                                                     settings.detector_threshold),
            })
        harvested = [f["name"] for f in self.folders()
                     if harvest.next_number([self.clip_root() / f["name"]], path.stem) > 1]
        return {
            "movie": str(path), "name": path.stem, "duration": analysis.duration,
            "width": analysis.width, "height": analysis.height, "shots": selection.shots,
            "rejected": selection.rejected, "pieces": pieces, "harvested_in": harvested,
            "people_checked": len(analysis.people) > 0,
        }

    # -- previews ----------------------------------------------------------------

    def preview(self, movie: str, start: float, end: float, height: int = 360) -> Path:
        path = self.movie_path(movie)
        self.analysis(path)  # only movies that were analyzed
        if not 0 <= start < end or end - start > 600:
            raise UserError("Bad preview range")
        if height not in (360, 720):
            raise UserError("Previews are 360 or 720 pixels high")
        stat = path.stat()
        key = hashlib.sha1(f"{path}|{stat.st_size}|{stat.st_mtime}|{start:.3f}|{end:.3f}|{height}"
                           .encode("utf-8")).hexdigest()[:16]
        target = self.settings.cache_dir / "harvest" / "previews" / f"{key}.mp4"
        if target.is_file():
            return target
        with self._lock:
            lock = self._preview_locks.setdefault(key, threading.Lock())
        with lock, self._previews:
            if target.is_file():
                return target
            target.parent.mkdir(parents=True, exist_ok=True)
            temp = target.with_name(target.stem + ".tmp.mp4")
            command = [ffmpeg(), "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", str(path),
                       "-t", f"{end - start:.3f}", "-map", "0:v:0", "-an", "-sn", "-dn",
                       "-map_chapters", "-1", "-vf", f"scale=-2:{height},format=yuv420p",
                       "-c:v", "libx264", "-preset", "veryfast", "-crf", "27" if height == 360 else "23",
                       "-movflags", "+faststart", str(temp)]
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                                    errors="replace")
            if result.returncode != 0:
                temp.unlink(missing_ok=True)
                raise UserError(f"Preview failed: {result.stderr.strip()[-300:]}")
            temp.replace(target)
        return target

    # -- exporting ---------------------------------------------------------------

    def export(self, movie: str, folder_name: str, name: str, clips: list[dict]) -> dict:
        path = self.movie_path(movie)
        analysis = self.analysis(path)
        folder = self.folder(folder_name)
        name = (name or path.stem).strip()
        if not name or any(c in name for c in '\\/:*?"<>|'):
            raise UserError("Give the clips a file name without \\ / : * ? \" < > |")
        pieces = []
        for clip in clips:
            start, end = float(clip["start"]), float(clip["end"])
            regions = str(clip.get("regions") or harvest.REGIONS)
            if regions not in ("LCR", "LC", "CR", "L", "C", "R"):
                raise UserError(f"Unknown crop: {regions}")
            if not 0 <= start < end <= analysis.duration + 0.5:
                raise UserError(f"Clip {start:.1f}-{end:.1f}s is outside the movie")
            crop = None
            if clip.get("crop") is not None:
                try:
                    left, right = (float(v) for v in clip["crop"])
                except (TypeError, ValueError):
                    raise UserError("A crop is [left, right] as fractions of the width") from None
                crop = harvest.free_crop(left, right, analysis.width, analysis.height,
                                         self.aspect())
            pieces.append(harvest.Piece(start=start, end=end, regions=regions,
                                        motion=float(clip.get("motion", 0)),
                                        people=float(clip.get("people", 0)),
                                        shot=int(clip.get("shot", 0)), crop=crop))
        if not pieces:
            raise UserError("No clips to export: keep at least one")
        pieces.sort(key=lambda p: p.start)
        job = self._start("export", path)

        def work():
            def progress(done: int, total: int, made: Path):
                job.progress = done / total
                job.stage = f"Cutting {done} of {total}"
                if job.cancel_requested and done < total:
                    raise Cancelled()

            made: list[Path] = []
            try:
                exported = harvest.export(path, analysis, pieces, folder, name,
                                          self.settings.harvest, review=False,
                                          progress=lambda d, t, p: (made.append(p),
                                                                    progress(d, t, p)))
            except Cancelled:
                job.result = {"folder": folder.name, "count": len(made),
                              "files": [p.name for p in made]}
                raise
            job.result = {"folder": folder.name, "count": len(exported),
                          "files": [e.path.name for e in exported]}

        self._run(job, work)
        return job.to_json()

    def show_folder(self, folder_name: str) -> None:
        folder = self.folder(folder_name)
        if not folder.is_dir():
            raise UserError(f"{folder} doesn't exist yet")
        os.startfile(folder)  # noqa: S606 - local folder in Explorer

    # -- jobs --------------------------------------------------------------------

    def cancel(self) -> Optional[dict]:
        if self.job and self.job.status == "running":
            self.job.cancel_requested = True
            self.job.stage = "Stopping…"
        return self.job.to_json() if self.job else None

    def _start(self, kind: str, movie: Path) -> HarvestJob:
        with self._lock:
            if self.job and self.job.status == "running":
                raise UserError(f"Still busy {'analyzing' if self.job.kind == 'analyze' else 'exporting'}"
                                f" {Path(self.job.movie).name}; wait or cancel it first")
            self.job = HarvestJob(id=uuid.uuid4().hex[:10], kind=kind, movie=str(movie))
            return self.job

    def _run(self, job: HarvestJob, work) -> None:
        def run():
            try:
                work()
                job.status, job.stage, job.progress = "done", "Done", 1.0
            except Cancelled:
                job.status, job.stage = "cancelled", "Cancelled"
            except Exception as error:  # noqa: BLE001 - shown in the GUI
                job.status, job.error = "failed", str(error) or error.__class__.__name__
            job.finished = time.time()

        threading.Thread(target=run, daemon=True).start()


def harvest_video_extensions() -> set[str]:
    from ..background import VIDEO_EXTENSIONS

    return VIDEO_EXTENSIONS


def format_minutes(seconds: float) -> str:
    if seconds < 90:
        return f"{max(1, round(seconds / 10) * 10):.0f} s"
    return f"{round(seconds / 60):.0f} min"


def pick_movie_file(title: str = "Choose a movie") -> Optional[str]:
    """A native 'Open' dialog (the server runs on this computer)."""
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        chosen = filedialog.askopenfilename(
            title=title,
            filetypes=[("Videos", "*.mp4 *.mkv *.mov *.m4v *.webm *.avi"), ("All files", "*.*")])
    finally:
        root.destroy()
    return chosen or None
