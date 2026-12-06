"""Qur'an metadata (bundled) and verse text / translations (quran.com, cached)."""

from __future__ import annotations

import json
import threading
import time
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import requests

API = "https://api.quran.com/api/v4"
DATA_DIR = Path(__file__).parent / "data"
TIMEOUT = 30


@dataclass(frozen=True)
class Chapter:
    number: int
    name: str
    arabic: str
    verses: int


@lru_cache(maxsize=None)
def chapters() -> dict[int, Chapter]:
    with open(DATA_DIR / "chapters.json", encoding="utf-8") as file:
        return {c["number"]: Chapter(**c) for c in json.load(file)}


def chapter(number: int) -> Chapter:
    try:
        return chapters()[number]
    except KeyError:
        raise ValueError(f"Chapter must be between 1 and 114, got {number}") from None


def find_chapter(name: str) -> Chapter | None:
    """Look up a chapter by its number or (loosely) by name, e.g. 'ankabut'."""
    if name.strip().isdigit():
        return chapters().get(int(name))
    wanted = _simplify(name)
    for item in chapters().values():
        if _simplify(item.name) == wanted:
            return item
    matches = [c for c in chapters().values() if wanted in _simplify(c.name)]
    return matches[0] if len(matches) == 1 else None


def _simplify(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower().removeprefix("al-").removeprefix("al "))


def validate_range(number: int, start: int, end: int) -> None:
    total = chapter(number).verses
    if not 1 <= start <= end <= total:
        raise ValueError(
            f"Verse range {start}-{end} is invalid for chapter {number} "
            f"({chapter(number).name} has {total} verses)"
        )


# --------------------------------------------------------------------------
# Text and translations
# --------------------------------------------------------------------------

_FOOTNOTES = re.compile(r"<sup[^>]*>.*?</sup>", re.DOTALL)
_TAGS = re.compile(r"<[^>]+>")
# Combining marks used in transliterations (macron, dot below, line below...)
# that fonts like Butler render badly. Accents such as é/ë are kept.
_TRANSLIT_MARKS = {"̄", "̣", "̱", "̆", "̂"}
_QUOTES = str.maketrans({"ʿ": "'", "ʾ": "'", "’": "'", "‘": "'"})


def clean_translation(text: str) -> str:
    text = _TAGS.sub("", _FOOTNOTES.sub("", text))
    text = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in text if ch not in _TRANSLIT_MARKS)
    text = unicodedata.normalize("NFC", text).translate(_QUOTES)
    text = text.replace("صَۣ", "صَ")
    return re.sub(r"\s+", " ", text).strip()


# Marks the quran.com text has but your chapter.csv files never use, so they are
# left out everywhere (new chapter.csv files and the Arabic updater alike): the
# rub' al-hizb sign ۞ that starts some verses, the small high rounded zero ۟
# (أُولَـٰٓئِكَ, not أُو۟لَـٰٓئِكَ) and three marks that each occur once in the Qur'an
# (small low seen ۣ in 52:37, empty centre low/high stops ۪ ۫ in 11:41 and 12:11).
_UNUSED_MARKS = str.maketrans("", "", "۞ۣ۪۟۫")


def clean_arabic(text: str) -> str:
    return " ".join(text.translate(_UNUSED_MARKS).split())


class QuranClient:
    """Fetches verse text and translations, caching every response on disk."""

    # Be gentle with quran.com: everything is cached, so each surah/translation is
    # fetched once ever; on top of that requests are spaced out, and "too many
    # requests" or a brief outage is retried after a pause instead of failing.
    MIN_INTERVAL = 0.5  # seconds between requests
    RETRIES = 4
    _last_request = 0.0
    _lock = threading.Lock()

    def __init__(self, cache_dir: Path):
        self.cache_dir = cache_dir

    def _request(self, url: str) -> requests.Response:
        delay = 1.0
        for attempt in range(self.RETRIES + 1):
            with QuranClient._lock:  # one request at a time, across threads
                wait = QuranClient._last_request + self.MIN_INTERVAL - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                try:
                    response = requests.get(url, timeout=TIMEOUT)
                finally:
                    QuranClient._last_request = time.monotonic()
            if response.status_code not in (429, 500, 502, 503, 504) or attempt == self.RETRIES:
                return response
            retry_after = response.headers.get("Retry-After", "")
            pause = float(retry_after) if retry_after.replace(".", "", 1).isdigit() else delay
            time.sleep(min(pause, 60))
            delay *= 2
        return response

    def _get(self, cache_name: str, url: str) -> dict:
        path = self.cache_dir / cache_name
        if path.is_file():
            with open(path, encoding="utf-8") as file:
                return json.load(file)
        try:
            response = self._request(url)
            response.raise_for_status()
        except requests.RequestException as error:
            raise ConnectionError(f"Could not reach quran.com ({url}): {error}") from error
        data = response.json()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False)
        return data

    def arabic(self, chapter_number: int) -> list[str]:
        data = self._get(
            f"uthmani_{chapter_number}.json",
            f"{API}/quran/verses/uthmani?chapter_number={chapter_number}",
        )
        return [clean_arabic(v["text_uthmani"]) for v in data["verses"]]

    def translation(self, chapter_number: int, translation_id: int) -> list[str]:
        data = self._get(
            f"translation_{translation_id}_{chapter_number}.json",
            f"{API}/quran/translations/{translation_id}?chapter_number={chapter_number}",
        )
        return [clean_translation(t["text"]) for t in data["translations"]]
