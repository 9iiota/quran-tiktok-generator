"""Filling in the 'verse' column of chapter.csv automatically.

After splitting verses into lines you don't have to type verse numbers: every
line is matched against the Qur'an text, walking through the verses in order,
and the first line of each verse gets its number.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from pathlib import Path
from typing import Optional

from rapidfuzz import fuzz

_LETTER_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه",
                             "ؤ": "و", "ئ": "ي", "ء": "", "ـ": ""})
MIN_START_SCORE = 70


def plain(text: str) -> str:
    """Arabic without diacritics and Qur'anic marks, for fuzzy comparison."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[ؐ-ؚۖ-ۭ]", "", text)
    text = text.translate(_LETTER_MAP)
    return re.sub(r"\s+", " ", text).strip()


def _prefix_score(line: str, verse: str) -> float:
    """How well `line` matches the beginning of `verse`."""
    if not line or not verse:
        return 0.0
    best = 0.0
    for extra in (-4, -2, 0, 2, 4):
        best = max(best, fuzz.ratio(line, verse[: max(len(line) + extra, 1)]))
    return best


def _containment(line: str, text: str) -> tuple[float, int]:
    """How well `line` appears somewhere in `text`, and where that match ends."""
    if not line or not text:
        return 0.0, 0
    if len(line) > len(text):
        return fuzz.ratio(line, text), len(text)
    alignment = fuzz.partial_ratio_alignment(line, text)
    return alignment.score, alignment.dest_end


def number_lines(lines: list[str], verses: dict[int, str]) -> list[Optional[int]]:
    """Return, per line, the verse it starts (or None for a continuation line).

    `verses` maps verse numbers to their text and should cover the range of
    the recitation.
    """
    plain_verses = {number: plain(text) for number, text in verses.items()}
    numbers = sorted(plain_verses)
    result: list[Optional[int]] = []
    current: Optional[int] = None
    remaining = ""

    for raw in lines:
        line = plain(raw)
        if not line:
            result.append(None)
            continue

        if current is None:
            # The recording may start in the middle of a verse, so look for the
            # line anywhere in each verse and take the earliest good match.
            scores = {n: _containment(line, plain_verses[n]) for n in numbers}
            top = max(score for score, _ in scores.values())
            current = next(n for n in numbers if scores[n][0] >= top - 3)
            remaining = plain_verses[current][scores[current][1]:].strip()
            result.append(current)
            continue

        upcoming = [n for n in numbers if n > current][:4]
        start_scores = {n: _prefix_score(line, plain_verses[n]) for n in upcoming}
        best_start = max(start_scores, key=lambda n: (start_scores[n], -n), default=None)
        start_score = start_scores.get(best_start, 0.0)

        continue_score, end = _containment(line, remaining)
        # Reciters often repeat a phrase, sometimes from an earlier verse.
        repeat_score = max(
            (_containment(line, plain_verses[n])[0] for n in numbers if current - 3 <= n <= current),
            default=0.0,
        )
        stays = max(continue_score, repeat_score)
        verse_finished = len(remaining) <= 2

        if verse_finished:
            starts_new = start_score >= 85 and start_score >= stays - 10
        else:
            starts_new = start_score >= MIN_START_SCORE and start_score > stays + 5

        if not starts_new:
            if continue_score >= repeat_score:
                remaining = remaining[end:].strip()
            else:
                # A repeat that runs to (or past) what was left of the verse
                # also completes it, e.g. "...bin-nawasi" then "...bin-nawasi wal-aqdam".
                verse = plain_verses[current]
                score, repeat_end = _containment(line, verse)
                if score >= 85 and repeat_end > len(verse) - len(remaining):
                    remaining = verse[repeat_end:].strip()
            result.append(None)
            continue

        current = best_start
        _, end = _containment(line, plain_verses[current])
        remaining = plain_verses[current][end:].strip()
        result.append(current)

    return result


def renumber_file(path: Path, chapter: int, verses: dict[int, str]) -> int:
    """Rewrite the 'verse' column of chapter.csv. Returns the number of verses found."""
    with open(path, encoding="utf-8-sig", newline="") as file:
        rows = list(csv.reader(file))
    header = [c.strip() for c in rows[0]]
    verse_col, text_col = header.index("verse"), header.index("ar")
    body = [r for r in rows[1:] if any(cell.strip() for cell in r)]
    for row in body:
        row.extend([""] * (len(header) - len(row)))
    numbers = number_lines([row[text_col] for row in body], verses)
    for row, number in zip(body, numbers):
        row[verse_col] = f"{chapter}:{number}" if number else ""
    with open(path, "w", encoding="utf-8", newline="") as file:
        csv.writer(file).writerows([header, *body])
    return sum(1 for n in numbers if n)
