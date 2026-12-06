"""How many background clips are usable at a given minimum clip length.

A clip is usable when the part the footage picker may use, its length minus a
small safety margin, divided by the footage speed, is at least the minimum
clip length (see background.plan_random_clips). Clip lengths are measured once
and cached in .cache/clips.json.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Optional

from . import config
from .background import END_MARGIN, ClipProbe, find_clips


def usable(length: Optional[float], minimum: float, speed: float = 1.0) -> bool:
    if not length:
        return False
    return max(length - END_MARGIN, 0) / speed >= minimum


def folders(settings: config.Settings) -> list[dict]:
    """Every clip folder any account uses, with the accounts using it."""
    result: dict[Path, list[str]] = {}
    for account in settings.accounts.values():
        for folder in account.clips:
            result.setdefault(folder, []).append(account.name)
    return [{"path": path, "accounts": names} for path, names in sorted(result.items())]


def _label(settings: config.Settings, path: Path) -> str:
    try:
        return path.relative_to(settings.root / "assets" / "background_clips").as_posix()
    except ValueError:
        return path.as_posix()


def measure(settings: config.Settings, progress: Optional[Callable[[int, int], None]] = None,
            only_cached: bool = False) -> list[dict]:
    """Clip lengths per folder: [{folder, accounts, total, lengths: [seconds or None]}].

    Unmeasured clips are measured (and cached) unless only_cached; then they
    show up as missing (None) so the caller can measure them later.
    """
    probe = ClipProbe(settings.cache_dir / "clips.json")
    found = []
    for item in folders(settings):
        try:
            clips = find_clips((item["path"],))
        except FileNotFoundError:
            clips = []
        found.append((item, clips))
    total = sum(len(c) for _, c in found)
    done = 0
    result = []
    for item, clips in found:
        lengths: list[Optional[float]] = []
        for clip in clips:
            length = probe.cached_duration(clip)
            if length is None and not only_cached:
                try:
                    length = probe(clip).duration
                except Exception:  # noqa: BLE001 - a broken file is simply not usable
                    length = 0.0
                if done % 25 == 0:
                    probe.save()
            lengths.append(length)
            done += 1
            if progress:
                progress(done, total)
        result.append({"folder": _label(settings, item["path"]), "accounts": item["accounts"],
                       "total": len(clips), "lengths": lengths})
    probe.save()
    return result


def counts(measured: list[dict], minimum: float, speed: float = 1.0) -> list[dict]:
    return [{"folder": m["folder"], "accounts": m["accounts"], "total": m["total"],
             "usable": sum(usable(length, minimum, speed) for length in m["lengths"]),
             "unmeasured": sum(length is None for length in m["lengths"])} for m in measured]


class Scanner:
    """Measures clip lengths in the background for the app, with progress."""

    def __init__(self, settings: config.Settings):
        self.settings = settings
        self.done = 0
        self.total = 0
        self.running = False
        self._lock = threading.Lock()

    def status(self) -> dict:
        measured = measure(self.settings, only_cached=True)
        missing = sum(1 for m in measured for length in m["lengths"] if length is None)
        if missing:
            self.start()
        return {"scanning": bool(missing), "done": self.done, "total": self.total,
                "folders": [{**{k: m[k] for k in ("folder", "accounts", "total")},
                             "lengths": [round(l, 3) if l is not None else None for l in m["lengths"]]}
                            for m in measured]}

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            self.running = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        def progress(done, total):
            self.done, self.total = done, total
        try:
            measure(self.settings, progress=progress)
        finally:
            self.running = False
