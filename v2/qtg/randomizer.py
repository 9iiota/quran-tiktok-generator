"""Picking a random video, favouring the ones made least often.

Every video listed in a videos.yaml (or the whole recitation, when there is no
list) is a candidate. A history file counts how often each video was made per
account. A video's chance is multiplied by `repeat_chance` (default 0.25) for every
time it was made more often than the least-made videos, so videos that were
never made are by far the most likely and over time everything gets made about
equally often (in simulations counts stay within 2-3 of each other).
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from .library import Recitation, VideoSpec

HISTORY_FILE = "random_history.json"


@dataclass(frozen=True)
class Candidate:
    recitation: Recitation
    spec: VideoSpec
    key: str


def video_key(recitation: Recitation, spec: VideoSpec, library_root: Path) -> str:
    folder = recitation.folder.relative_to(library_root).as_posix()
    return f"{folder} | {spec.verses_label}" + (f" | {spec.name}" if spec.name else "")


def candidates(recitations: Iterable[Recitation], library_root: Path) -> list[Candidate]:
    result = []
    for recitation in recitations:
        if not recitation.is_ready:  # no chapter.csv or markers yet: not finished
            continue
        try:
            specs = recitation.videos
        except Exception:  # noqa: BLE001 - a broken videos.yaml just isn't a candidate
            continue
        for spec in specs:
            result.append(Candidate(recitation, spec, video_key(recitation, spec, library_root)))
    return result


RECENT_KEY = "_recent"  # counted picks, newest last, so they can be undone
RECENT_KEEP = 100
NEVER_KEY = "_never"  # videos never picked at random (any account)


class History:
    """How often each video was made, per account. Saved as JSON:
    {account: {video key: count}, "_recent": [[account, video key], ...],
     "_never": [video key, ...]}."""

    def __init__(self, path: Path):
        self.path = path
        self.data: dict[str, dict[str, int]] = {}
        self.recent: list[list[str]] = []
        self.never: set[str] = set()
        if path.is_file():
            with open(path, encoding="utf-8") as file:
                self.data = json.load(file)
            self.recent = self.data.pop(RECENT_KEY, [])
            self.never = set(self.data.pop(NEVER_KEY, []))

    def is_never(self, key: str) -> bool:
        return key in self.never

    def set_never(self, key: str, never: bool = True) -> None:
        """Never pick this video at random (for every account), or allow it again."""
        if never:
            self.never.add(key)
        else:
            self.never.discard(key)
        self.save()

    def record(self, account: str, key: str) -> None:
        """Count a made video and remember it, so it can be undone."""
        self.recent.append([account, key])
        self.add(account, key)

    def undo(self) -> tuple[str, str] | None:
        """Take back the most recently recorded pick."""
        while self.recent:
            account, key = self.recent.pop()
            if self.count(account, key) > 0:
                self.set(account, key, self.count(account, key) - 1)
                return account, key
        self.save()
        return None

    def count(self, account: str, key: str) -> int:
        return self.data.get(account, {}).get(key, 0)

    def add(self, account: str, key: str) -> None:
        counts = self.data.setdefault(account, {})
        counts[key] = counts.get(key, 0) + 1
        self.save()

    def set(self, account: str, key: str, count: int) -> None:
        counts = self.data.setdefault(account, {})
        if count <= 0:
            counts.pop(key, None)
        else:
            counts[key] = count
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        data = {**self.data, RECENT_KEY: self.recent[-RECENT_KEEP:], NEVER_KEY: sorted(self.never)}
        with open(temp, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=1, ensure_ascii=False, sort_keys=True)
        temp.replace(self.path)  # never leave a half-written history behind


def weights(pool: list[Candidate], history: History, account: str,
            repeat_chance: float = 0.25) -> list[float]:
    """Each video's relative chance; 0 for videos set to "never"."""
    counts = [history.count(account, c.key) for c in pool]
    allowed = [n for n, c in zip(counts, pool) if not history.is_never(c.key)]
    lowest = min(allowed, default=0)
    # 0 ** 0 == 1: with repeat_chance 0 only the least-made videos can be picked.
    return [0.0 if history.is_never(c.key) else repeat_chance ** (n - lowest)
            for n, c in zip(counts, pool)]


def allowed(pool: list[Candidate], history: History) -> list[Candidate]:
    """The videos that may be picked at random."""
    return [c for c in pool if not history.is_never(c.key)]


def pick(pool: list[Candidate], history: History, account: str,
         rng: Optional[random.Random] = None, repeat_chance: float = 0.25) -> Candidate:
    if not pool:
        raise ValueError("There are no videos to pick from")
    pool = allowed(pool, history)
    if not pool:
        raise ValueError("Every matching video is set to 'never pick'")
    rng = rng or random.Random()
    return rng.choices(pool, weights=weights(pool, history, account, repeat_chance), k=1)[0]
