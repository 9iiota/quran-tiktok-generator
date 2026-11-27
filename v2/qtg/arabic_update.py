"""Bringing old chapter.csv files up to the current Arabic text, keeping your splits.

Old files use a simplified spelling (plain alif, fewer marks); newer ones use
the Uthmani text from quran.com. For every line, the matching words of the
Uthmani text are found by comparing the letters without their diacritics, so
the way you split (and repeated) the verse is kept.

Every line gets the current text (stop marks included). Each also gets a
confidence score; weaker matches are flagged "check" so you look at them first.
"outdated" says whether the line's spelling actually differs (ignoring stop
marks), which is what decides if a file still counts as old.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Optional

from rapidfuzz import fuzz

from .library import Line
from .numbering import plain

MARK_ONLY = re.compile(r"^[ؐ-ؚۖ-ۭ۞۩]+$")
SURE = 90  # below this a line is marked "check this line"


@dataclass(frozen=True)
class Token:
    text: str  # Uthmani word, with any stop mark that follows it
    plain: str
    verse: int
    word: str = ""  # the word alone, without the stop mark


@dataclass(frozen=True)
class Proposal:
    number: int  # line number in chapter.csv
    old: str
    new: str
    score: float
    outdated: bool = True  # the spelling differs (not just a missing stop mark)

    @property
    def changed(self) -> bool:
        return self.new != self.old

    @property
    def status(self) -> str:
        """'same' (nothing to do), 'updated', or 'check' (updated, weaker match: look at it)."""
        if not self.changed:
            return "same"
        return "updated" if self.score >= SURE else "check"


def tokens(verses: dict[int, str]) -> list[Token]:
    """The Uthmani words of the verses in order; stop marks stick to the word before."""
    result: list[Token] = []
    for number in sorted(verses):
        leading = ""
        for word in verses[number].split():
            if MARK_ONLY.match(word):
                if result and result[-1].verse == number:
                    last = result[-1]
                    result[-1] = Token(f"{last.text} {word}", last.plain, last.verse, last.word)
                elif word != "۞":  # your files leave out the ۞ that starts some verses
                    leading = f"{leading}{word} "
                continue
            result.append(Token(leading + word, plain(word), number, word))
            leading = ""
    return result


def is_current(text: str, verses: dict[int, str]) -> bool:
    """True when the line is already a run of whole words of the Uthmani text."""
    words = text.split()
    if not words:
        return False
    for verse in verses.values():
        verse_words = verse.split()
        for start in range(len(verse_words) - len(words) + 1):
            if verse_words[start:start + len(words)] == words:
                return True
    return False


def best_window(line: str, words: list[Token], expected: int) -> tuple[float, int, int]:
    """The run of words that best matches `line`; ties go to the expected position."""
    target = plain(line)
    size = len(target.split())
    best = (0.0, 0, 0)
    best_key = (-1.0, 0)
    for start in range(len(words)):
        for length in range(max(1, size - 2), size + 3):
            end = start + length
            if end > len(words):
                break
            score = fuzz.ratio(target, " ".join(w.plain for w in words[start:end]))
            key = (score, -abs(start - expected))
            if key > best_key:
                best_key, best = key, (score, start, end)
    return best


def propose(lines: list[Line], verses: dict[int, str]) -> list[Proposal]:
    """A suggested new Arabic text for every line (see module docstring)."""
    proposals = []
    previous_verse: Optional[int] = None
    position = 0  # where in the current verse the next line should start
    for line in lines:
        if not line.arabic.strip():
            proposals.append(Proposal(line.number, line.arabic, line.arabic, 100.0, False))
            continue
        if line.verse != previous_verse:
            previous_verse, position = line.verse, 0
        # Look in this verse, the three before (repeats) and the next one (a line
        # can run on into the next verse).
        nearby = {v: t for v, t in verses.items() if line.verse - 3 <= v <= line.verse + 1}
        words = tokens(nearby)
        here = next((i for i, w in enumerate(words) if w.verse == line.verse), 0)
        score, start, end = best_window(line.arabic, words, here + position)
        window = words[start:end]
        new = " ".join(w.text for w in window)
        current = line.arabic.split() in (new.split(), [w.word for w in window])
        proposals.append(Proposal(line.number, line.arabic, new,
                                  100.0 if current else round(score, 1), not current))
        if score >= SURE and words[start].verse == line.verse:
            position = max(position, end - here)
    return proposals


def summary(proposals: list[Proposal]) -> dict[str, int]:
    counts = {"same": 0, "updated": 0, "check": 0, "outdated": 0}
    for proposal in proposals:
        counts[proposal.status] += 1
        counts["outdated"] += proposal.outdated
    return counts


def word_diff(old: str, new: str) -> tuple[list[dict], list[dict]]:
    """Compare two lines word by word, by their letters (diacritics ignored).

    Returns (old words, new words); each word is {"text", "changed"}. A word is
    "changed" when its letters differ, i.e. a real difference in wording, not
    just the spelling update.
    """
    old_words, new_words = old.split(), new.split()
    old_keys = [plain(w) for w in old_words]
    new_keys = [plain(w) for w in new_words]
    old_out = [{"text": w, "changed": True} for w in old_words]
    new_out = [{"text": w, "changed": True} for w in new_words]
    # Stop marks are part of the update, never a difference in wording.
    for out, keys in ((old_out, old_keys), (new_out, new_keys)):
        for word, key in zip(out, keys):
            if not key:
                word["changed"] = False
    matcher = difflib.SequenceMatcher(a=old_keys, b=new_keys, autojunk=False)
    for block in matcher.get_matching_blocks():
        for k in range(block.size):
            old_out[block.a + k]["changed"] = False
            new_out[block.b + k]["changed"] = False
    return old_out, new_out
