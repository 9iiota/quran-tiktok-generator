"""High level operations used by the CLI: init, check, plan and make videos."""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import quran
from .background import (ClipProbe, Plan, find_clips, plan_random_clips, plan_single_video,
                         validate_plan)
from .config import Account, Settings
from .library import (LINES_FILE, VIDEOS_FILE, Line, NeedsNumbering, Recitation, VideoSpec,
                      add_translation, folder_name, write_lines)
from .numbering import plain, renumber_file
from .timeline import Timeline, TimelineError, build_timeline, check_alignment


def quran_client(settings: Settings) -> quran.QuranClient:
    return quran.QuranClient(settings.cache_dir / "quran")


def clip_probe(settings: Settings) -> ClipProbe:
    return ClipProbe(settings.cache_dir / "clips.json")


def audio_duration(path: Path) -> float:
    from moviepy.video.io.ffmpeg_reader import ffmpeg_parse_infos

    return float(ffmpeg_parse_infos(str(path))["duration"])


# --------------------------------------------------------------------------
# Creating recitations
# --------------------------------------------------------------------------

VIDEOS_TEMPLATE = """\
# Videos to make from this recitation. Run them with:  python -m qtg make
# Leave the list empty to make one video of the whole recitation.
#
# Per video you can set:
#   verses: 5-9            the verses to show (required)
#   end_offset: -0.4       seconds added to the video end (default 0.0)
#   offset: -0.2           seconds added to every line start (default -0.2)
#   start_offset: -0.5     seconds added to the video start (default = offset)
#   start_line / end_line  force the first/last line (row numbers in chapter.csv)
#   cut_on_lines: false    don't start new footage at every line
#   background: video.mp4  use one video file in this folder as background
#   background_start: 0    seconds into that video to start (default: in sync with the audio)
#   background_x: 300      horizontal pixel offset into that background video
#   name: short label      shown in 'qtg list'
#
# Top-level options (apply to all videos): reciter, audio, cut_on_lines, offset,
# start_offset, end_offset.

videos:
{videos}
"""


def videos_template(first: int, last: int) -> str:
    verses = str(first) if first == last else f"{first}-{last}"
    return VIDEOS_TEMPLATE.format(videos=f"  - verses: {verses}")


def init_recitation(settings: Settings, recitation: Recitation) -> list[str]:
    """Create chapter.csv (one row per verse, with translations) and videos.yaml."""
    done = []
    client = quran_client(settings)
    chapter = recitation.chapter
    if not recitation.lines_path.is_file():
        if not recitation.folder_verses:
            raise ValueError(f"Folder name '{recitation.folder.name}' must include the verses, "
                             "e.g. 'Al-Mulk (67.1-30)'")
        first, last = recitation.folder_verses
        quran.validate_range(chapter.number, first, last)
        arabic = client.arabic(chapter.number)
        languages = list(settings.languages)
        translations = {lang: client.translation(chapter.number, tid)
                        for lang, tid in settings.languages.items()}
        lines = [
            Line(number=i, verse=v, starts_verse=True, arabic=arabic[v - 1],
                 translations={lang: translations[lang][v - 1] for lang in languages})
            for i, v in enumerate(range(first, last + 1), start=1)
        ]
        write_lines(recitation.lines_path, chapter.number, lines, languages)
        recitation.reload()
        done.append(f"created {LINES_FILE} with {len(lines)} verses ({', '.join(languages)})")
    if not recitation.videos_path.is_file():
        first, last = recitation.verse_range
        recitation.videos_path.write_text(videos_template(first, last), encoding="utf-8")
        done.append(f"created {VIDEOS_FILE}")
    return done


def new_recitation(settings: Settings, reciter: str, chapter_ref: str, verses: str,
                   audio: Optional[Path]) -> Recitation:
    chapter = quran.find_chapter(chapter_ref)
    if chapter is None:
        raise ValueError(f"Unknown chapter '{chapter_ref}' (use its number, e.g. 67)")
    match = re.fullmatch(r"(\d+)(?:-(\d+))?", verses.strip())
    if not match:
        raise ValueError(f"Invalid verses '{verses}' (expected e.g. 1-30)")
    first, last = int(match.group(1)), int(match.group(2) or match.group(1))
    quran.validate_range(chapter.number, first, last)

    folder = settings.recitations_dir / reciter.strip() / folder_name(chapter, first, last)
    folder.mkdir(parents=True, exist_ok=True)
    if audio:
        if not audio.is_file():
            raise FileNotFoundError(f"Audio file not found: {audio}")
        target = folder / f"audio{audio.suffix.lower()}"
        if not target.exists():
            shutil.copy2(audio, target)
    recitation = Recitation(folder)
    init_recitation(settings, recitation)
    return recitation


def number_verses(settings: Settings, recitation: Recitation) -> str:
    """Fill in the 'verse' column of chapter.csv by matching the Qur'an text."""
    chapter = recitation.chapter
    arabic = quran_client(settings).arabic(chapter.number)
    first, last = recitation.folder_verses or (1, chapter.verses)
    verses = {v: arabic[v - 1] for v in range(first, min(last, chapter.verses) + 1)}
    found = renumber_file(recitation.lines_path, chapter.number, verses)
    recitation.reload()
    return f"numbered {found} verses in {LINES_FILE} (check the 'verse' column)"


def ensure_numbered(settings: Settings, recitation: Recitation) -> Optional[str]:
    try:
        recitation.lines
    except NeedsNumbering:
        return number_verses(settings, recitation)
    return None


NEXT_STEPS = """Next steps for {title}:
  1. Place a marker in Adobe Audition at the start of every line you want on
     screen, plus one at the end, and export them as Markers.csv into:
     {folder}
  2. Split the Arabic and translation in chapter.csv the same way: one row per
     marker (leave 'verse' empty on the extra rows of a verse).
  3. Run make again."""


def ensure_ready(settings: Settings, recitation: Recitation) -> tuple[bool, list[str]]:
    """Like v1's first run: create a missing chapter.csv (and videos.yaml), and
    say what to do next when there are no markers yet. Returns (ready, messages)."""
    messages = []
    if not recitation.lines_path.is_file():
        messages += [f"{recitation.title}: {m}" for m in init_recitation(settings, recitation)]
    if not recitation.has_markers:
        messages.append(NEXT_STEPS.format(title=recitation.title, folder=recitation.folder))
        return False, messages
    return True, messages


def ensure_translation(settings: Settings, recitation: Recitation, language: str) -> Optional[str]:
    """Add the account's language to chapter.csv if it is missing."""
    if language in recitation.languages:
        return None
    client = quran_client(settings)
    translations = client.translation(recitation.chapter.number, settings.languages[language])
    needs_split = add_translation(recitation.lines_path, recitation.chapter.number,
                                  language, translations)
    recitation.reload()
    message = f"added '{language}' translations to {LINES_FILE}"
    if needs_split:
        message += (" - verses split over several lines got the full translation on their "
                    "first line only; split it by hand for the best result")
    return message


# --------------------------------------------------------------------------
# Updating old Arabic text (see arabic_update)
# --------------------------------------------------------------------------


def arabic_proposals(settings: Settings, recitation: Recitation):
    """Suggested current (Uthmani) Arabic for every line, keeping your splits."""
    from .arabic_update import propose

    verses = quran_client(settings).arabic(recitation.chapter.number)
    return propose(recitation.lines, {v: verses[v - 1] for v in range(1, len(verses) + 1)})


def apply_arabic(recitation: Recitation, proposals, backup: bool = True) -> int:
    """Write the current Arabic into every line of chapter.csv (other columns untouched).

    A copy of the old file is kept as chapter.csv.bak. Returns the number of
    lines changed.
    """
    import csv

    path = recitation.lines_path
    with open(path, encoding="utf-8-sig", newline="") as file:
        rows = list(csv.reader(file))
    header = [c.strip() for c in rows[0]]
    text_col = header.index("ar")
    content = [r for r in rows[1:] if any(cell.strip() for cell in r)]
    by_number = {p.number: p for p in proposals}
    changed = 0
    for number, row in enumerate(content, start=1):
        proposal = by_number.get(number)
        if proposal and proposal.changed:
            row.extend([""] * (len(header) - len(row)))
            row[text_col] = proposal.new
            changed += 1
    if changed:
        if backup:
            path.with_name(path.name + ".bak").write_bytes(path.read_bytes())
        with open(path, "w", encoding="utf-8", newline="") as file:
            csv.writer(file).writerows([header, *content])
        recitation.reload()
    return changed


# --------------------------------------------------------------------------
# Checking
# --------------------------------------------------------------------------


@dataclass
class Report:
    recitation: Recitation
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Media you add yourself (audio, background videos) that isn't there yet. Not an
    # error: the repository ships text and timing only, so a fresh clone has none.
    missing: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def check(settings: Settings, recitation: Recitation, check_text: bool = False,
          fix: bool = False) -> Report:
    report = Report(recitation)
    if fix:
        message = ensure_numbered(settings, recitation)
        if message:
            report.warnings.append(message)
    try:
        recitation.audio_path
        has_audio = True
    except FileNotFoundError as error:
        report.missing.append(str(error))
        has_audio = False

    try:
        lines = recitation.lines
    except (FileNotFoundError, ValueError) as error:
        report.errors.append(str(error))
        return report

    try:
        boundaries = recitation.boundaries
    except (FileNotFoundError, ValueError) as error:
        report.errors.append(str(error))
        return report

    problem = check_alignment(lines, boundaries)
    if problem:
        report.warnings.append(problem)

    for line in lines:
        if not line.arabic:
            report.warnings.append(f"line {line.number} has no Arabic text")
        for lang in recitation.languages:
            if line.arabic and not line.translations.get(lang):
                report.warnings.append(f"line {line.number} has no '{lang}' translation")

    duration = None
    try:
        specs = recitation.videos
    except (ValueError, TypeError) as error:
        report.errors.append(str(error))
        specs = []
    for spec in specs:
        if spec.background and not spec.background.is_file():
            report.missing.append(f"video {spec.label}: background {spec.background.name} not found")
        if len(boundaries) == len(lines) and not has_audio:
            continue  # no end marker: the end is the audio's length, unknown without it
        try:
            if len(boundaries) == len(lines) and duration is None:
                duration = audio_duration(recitation.audio_path)
            timing = spec.resolved_timing(settings.account(None).timing)
            build_timeline(lines, boundaries, spec, timing, duration)
        except (TimelineError, ValueError, FileNotFoundError) as error:
            report.errors.append(f"video {spec.label}: {error}")

    if check_text:
        try:
            _check_text(settings, recitation, lines, report)
        except ConnectionError as error:
            report.warnings.append(str(error))
    return report


def _check_text(settings: Settings, recitation: Recitation, lines: list[Line], report: Report):
    """Compare every line with the Qur'an text and with automatic numbering."""
    from rapidfuzz import fuzz

    from .numbering import number_lines

    verses = quran_client(settings).arabic(recitation.chapter.number)
    for line in lines:
        if line.arabic and not 1 <= line.verse <= len(verses):
            report.errors.append(f"line {line.number}: verse {line.verse} does not exist")
            return
    first = min(l.verse for l in lines)
    last = max(l.verse for l in lines)
    if recitation.folder_verses:
        first, last = min(first, recitation.folder_verses[0]), max(last, recitation.folder_verses[1])
    text = {v: verses[v - 1] for v in range(first, min(last, len(verses)) + 1)}

    for line in lines:
        if line.arabic:
            # Reciters repeat phrases, sometimes from the verses just before.
            score = max(fuzz.partial_ratio(plain(line.arabic), plain(text[v]))
                        for v in range(line.verse - 3, line.verse + 1) if v in text)
            if score < 80:
                report.warnings.append(
                    f"line {line.number}: text does not match verse {line.verse} well ({score:.0f}%)")

    suggested = number_lines([l.arabic for l in lines], text)
    for line, verse in zip(lines, suggested):
        actual = line.verse if line.starts_verse else None
        if verse != actual:
            what = f"starts verse {verse}" if verse else "continues the previous verse"
            report.warnings.append(f"line {line.number}: automatic numbering thinks this line {what}")


# --------------------------------------------------------------------------
# Making videos
# --------------------------------------------------------------------------


@dataclass
class Prepared:
    recitation: Recitation
    spec: VideoSpec
    account: Account
    timeline: Timeline
    plan: Plan
    output: Path


def made_info(settings: Settings, recitation: Recitation, spec: VideoSpec, account: Account,
              continuous: bool = False, preview: bool = False, keep_duration: bool = False) -> dict:
    """What goes into a plan's "made" section: enough to make the video again."""
    return {
        "recitation": recitation.folder.relative_to(settings.recitations_dir).as_posix(),
        "first": spec.first_verse,
        "last": spec.last_verse,
        "name": spec.name,
        "account": account.name,
        "continuous": bool(continuous),
        "preview": bool(preview),
        "keep_duration": bool(keep_duration),
    }


def video_duration(recitation: Recitation, spec: VideoSpec, account: Account) -> float:
    """How long a video will be, in seconds (without making it)."""
    lines, boundaries = recitation.lines, recitation.boundaries
    duration = audio_duration(recitation.audio_path) if len(boundaries) == len(lines) else None
    return build_timeline(lines, boundaries, spec, spec.resolved_timing(account.timing),
                          duration).duration


def output_path(settings: Settings, recitation: Recitation, spec: VideoSpec, account: Account) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d %H.%M.%S")
    name = (f"{recitation.chapter.name} ({recitation.chapter.number}.{spec.verses_label}) - "
            f"{recitation.reciter} - {account.name} {account.language} {stamp}.mp4")
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    return settings.output_dir / account.name / name


def prepare(settings: Settings, recitation: Recitation, spec: VideoSpec, account: Account,
            seed: Optional[int] = None, plan_file: Optional[Path] = None,
            log=print) -> Prepared:
    for step in (ensure_numbered, lambda s, r: ensure_translation(s, r, account.language)):
        message = step(settings, recitation)
        if message:
            log(message)

    lines = recitation.lines
    boundaries = recitation.boundaries
    if len(boundaries) > len(lines) + 1:
        raise ValueError(
            f"Markers.csv has {len(boundaries)} markers but chapter.csv has {len(lines)} lines "
            f"(expected {len(lines) + 1}: one per line plus one at the end). Split the text in "
            "chapter.csv to match your markers, then run make again."
        )
    duration = None
    if len(boundaries) == len(lines):
        duration = audio_duration(recitation.audio_path)
    timing = spec.resolved_timing(account.timing)
    timeline = build_timeline(lines, boundaries, spec, timing, duration)

    probe = clip_probe(settings)
    single = spec.background is not None
    if plan_file:
        plan = Plan.load(plan_file)
    elif single:
        plan = plan_single_video(timeline, spec.background, probe, account.video.size,
                                 settings.root, spec.background_x, spec.background_y,
                                 spec.background_start)
    else:
        find_clips(account.clips)
        plan = plan_random_clips(timeline, account, probe, settings.root, seed,
                                 cut_on_lines=spec.cut_on_lines)
    validate_plan(plan, timeline, single)
    probe.save()

    return Prepared(recitation, spec, account, timeline, plan,
                    output_path(settings, recitation, spec, account))
