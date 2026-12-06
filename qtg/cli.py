"""Command line interface.  Run ``python -m qtg --help``."""

from __future__ import annotations

import argparse
import dataclasses
import json
import random
import re
import sys
import time
from pathlib import Path
from typing import Optional

from colorama import Fore, Style, just_fix_windows_console

from . import config, pipeline, timecode
from .library import TIMING_KEYS, Library, Recitation, VideoSpec, parse_verses

VERSES_TOKEN = re.compile(r"^\d+(?:-\d+)?$")


# --------------------------------------------------------------------------
# Output helpers
# --------------------------------------------------------------------------


# Started without a console (pythonw, e.g. the taskbar shortcut): Python has no
# stdout/stderr, so send them to a log file before anything tries to use them.
WINDOWLESS = sys.stdout is None or sys.stderr is None
LOG_FILE = config.ROOT / ".cache" / "gui.log"
if WINDOWLESS:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    sys.stdout = sys.stderr = open(LOG_FILE, "a", encoding="utf-8", buffering=1)

USE_COLOR = not WINDOWLESS and sys.stdout.isatty()


def say(message: str, color: str = "") -> None:
    if USE_COLOR and color:
        print(f"{color}{message}{Style.RESET_ALL}")
    else:
        print(message)


def ok(message: str) -> None:
    say(message, Fore.GREEN)


def warn(message: str) -> None:
    say(message, Fore.YELLOW)


def fail(message: str) -> None:
    say(message, Fore.RED)


def choose(title: str, options: list[str], allow_all: bool = False) -> Optional[list[int]]:
    """Ask the user to pick from a numbered list. Returns chosen indexes."""
    say(title, Fore.CYAN)
    for index, option in enumerate(options, start=1):
        print(f"  {index:>3}. {option}")
    hint = "number" + (", 'a' for all" if allow_all else "") + ", or Enter to cancel"
    while True:
        try:
            answer = input(f"Choose ({hint}): ").strip().lower()
        except EOFError:
            return None
        if not answer:
            return None
        if allow_all and answer == "a":
            return list(range(len(options)))
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return [int(answer) - 1]
        # Typing text filters the list.
        filtered = [i for i, o in enumerate(options) if answer in o.lower()]
        if len(filtered) == 1:
            return filtered
        warn(f"'{answer}' is not a valid choice")


# --------------------------------------------------------------------------
# Selecting recitations / videos from command line words
# --------------------------------------------------------------------------


def split_query(words: list[str]) -> tuple[list[str], Optional[str]]:
    verses = [w for w in words if VERSES_TOKEN.match(w)]
    rest = [w for w in words if not VERSES_TOKEN.match(w)]
    return rest, (verses[-1] if verses else None)


def pick_recitations(library: Library, words: list[str], interactive: bool,
                     allow_many: bool = False) -> list[Recitation]:
    found = library.find(words)
    exact = [r for r in found if r.folder.name.lower() in {w.lower() for w in words}]
    if len(found) > 1 and len(exact) == 1:
        found = exact  # e.g. "As-Saffat (37.123-132)" next to "As-Saffat (37.123-132)_"
    if not found:
        fail(f"No recitation matches: {' '.join(words) or '(anything)'}")
        return []
    if len(found) == 1 or allow_many:
        return found
    if not interactive:
        fail(f"{len(found)} recitations match; be more specific:")
        for r in found[:20]:
            print(f"  {r.title}")
        return []
    if not words:
        reciters = sorted({r.reciter for r in found}, key=str.lower)
        choice = choose("Reciter:", reciters)
        if not choice:
            return []
        found = [r for r in found if r.reciter == reciters[choice[0]]]
        if len(found) == 1:
            return found
    choice = choose("Recitation:", [r.title for r in found])
    return [found[choice[0]]] if choice else []


def pick_videos(recitation: Recitation, verses: Optional[str], interactive: bool,
                all_videos: bool, name: Optional[str] = None) -> list[VideoSpec]:
    specs = recitation.videos
    if name:
        specs = [s for s in specs if s.name and name.lower() in s.name.lower()]
        if not specs:
            fail(f"No video named '{name}' in {recitation.title}")
            return []
    if verses:
        first, last = parse_verses(verses)
        matching = [s for s in specs if (s.first_verse, s.last_verse) == (first, last)]
        if len(matching) > 1 and not all_videos and interactive:
            choice = choose(f"Several videos for verses {verses}:", [describe(s) for s in matching])
            return [matching[choice[0]]] if choice else []
        if matching:
            return matching if all_videos else matching[:1]
        # Not in videos.yaml: make it ad hoc with the recitation's default timing.
        folder_timing = {k: recitation.config[k] for k in TIMING_KEYS if k in recitation.config}
        return [VideoSpec(first, last, timing=folder_timing)]
    if len(specs) == 1 or all_videos:
        return specs
    if not interactive:
        fail(f"{recitation.title} has {len(specs)} videos; add the verses (e.g. "
             f"{specs[0].verses_label}) or --all")
        return []
    choice = choose(f"Video from {recitation.title}:", [describe(s) for s in specs], allow_all=True)
    return [specs[i] for i in choice] if choice else []


def describe(spec: VideoSpec) -> str:
    extras = [f"{k}={v}" for k, v in spec.timing.items()]
    if spec.start_line:
        extras.append(f"start_line={spec.start_line}")
    if spec.end_line:
        extras.append(f"end_line={spec.end_line}")
    if spec.background:
        extras.append(f"background={spec.background.name}")
    if spec.cut_on_lines is not None:
        extras.append(f"cut_on_lines={spec.cut_on_lines}")
    label = spec.verses_label + (f" ({spec.name})" if spec.name else "")
    return label + (f"   [{', '.join(extras)}]" if extras else "")


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------


def cmd_list(settings: config.Settings, args) -> int:
    library = Library(settings.recitations_dir)
    recitations = library.find(args.words)
    current = None
    for recitation in recitations:
        if recitation.reciter != current:
            current = recitation.reciter
            say(current, Fore.CYAN)
        try:
            videos = ", ".join(s.verses_label for s in recitation.videos)
        except Exception as error:  # noqa: BLE001 - show the problem inline
            videos = f"{Fore.RED}{error}{Style.RESET_ALL}"
        print(f"  {recitation.folder.name:<40} videos: {videos}")
    say(f"\n{len(recitations)} recitation(s)")
    return 0


def cmd_show(settings: config.Settings, args) -> int:
    library = Library(settings.recitations_dir)
    words, _ = split_query(args.words)
    found = pick_recitations(library, words, interactive=True)
    if not found:
        return 1
    recitation = found[0]
    message = pipeline.ensure_numbered(settings, recitation)
    if message:
        warn(message)
    say(recitation.title, Fore.CYAN)
    print(f"  audio: {recitation.audio_path.name}   languages: {', '.join(recitation.languages)}")
    boundaries = recitation.boundaries
    for index, line in enumerate(recitation.lines):
        time_text = timecode.format(boundaries[index].start) if index < len(boundaries) else "?"
        verse = f"{recitation.chapter.number}:{line.verse}" if line.starts_verse else ""
        translation = next(iter(line.translations.values()), "")
        print(f"  {line.number:>3}  {time_text:>9}  {verse:<7} {translation[:70]}")
    if len(boundaries) > len(recitation.lines):
        print(f"  end  {timecode.format(boundaries[len(recitation.lines)].start):>9}")
    say("Videos:", Fore.CYAN)
    for spec in recitation.videos:
        print(f"  {describe(spec)}")
    return 0


def cmd_check(settings: config.Settings, args) -> int:
    library = Library(settings.recitations_dir)
    recitations = library.find(args.words)
    failed = waiting = 0
    for recitation in recitations:
        report = pipeline.check(settings, recitation, check_text=args.text, fix=args.fix)
        waiting += bool(report.missing)
        if report.errors:
            failed += 1
            fail(f"✗ {recitation.title}")
        elif report.warnings and not args.quiet:
            warn(f"! {recitation.title}")
        elif report.missing and not args.quiet:
            print(f"· {recitation.title}")
        elif not args.quiet:
            ok(f"✓ {recitation.title}")
        for error in report.errors:
            fail(f"    error: {error}")
        if not args.quiet:
            for warning in report.warnings:
                warn(f"    warning: {warning}")
            for item in report.missing:
                print(f"    to add: {item}")
    summary = f"\n{len(recitations)} checked, {failed} with errors"
    if waiting:
        summary += (f", {waiting} still need audio or footage you add yourself"
                    " (see 'What you add yourself' in the README)")
    say(summary, Fore.RED if failed else Fore.GREEN)
    return 1 if failed else 0


def cmd_arabic(settings: config.Settings, args) -> int:
    """Bring old chapter.csv files up to the current (Uthmani) Arabic text."""
    from .arabic_update import summary

    library = Library(settings.recitations_dir)
    if args.old:
        found = []
        for recitation in library.find(args.words):
            if not recitation.lines_path.is_file():
                continue
            try:
                proposals = pipeline.arabic_proposals(settings, recitation)
            except (ValueError, ConnectionError) as error:
                warn(f"{recitation.title}: {error}")
                continue
            counts = summary(proposals)
            if counts["outdated"]:
                found.append((recitation, proposals, counts))
                print(f"  {recitation.title:<60} {counts['outdated']:>3} of {len(proposals)} lines old"
                      + (f", {counts['check']} to check" if counts["check"] else ""))
        say(f"\n{len(found)} recitation(s) with the older Arabic text", Fore.CYAN)
        if found and args.apply:
            if not ask_yes_no(f"Update all {len(found)}? (backups are kept as chapter.csv.bak)"):
                return 0
            for recitation, proposals, _ in found:
                ok(f"{recitation.title}: {pipeline.apply_arabic(recitation, proposals)} lines updated")
        elif found:
            print("Preview one:  python -m qtg arabic <words>   ·   update all:  "
                  "python -m qtg arabic --old --apply")
        return 0

    recitations = pick_recitations(library, args.words, interactive=sys.stdin.isatty())
    if not recitations:
        return 1
    recitation = recitations[0]
    message = pipeline.ensure_numbered(settings, recitation)
    if message:
        warn(message)
    proposals = pipeline.arabic_proposals(settings, recitation)
    say(recitation.title, Fore.CYAN)
    labels = {"same": ("=", ""), "updated": ("✓", Fore.GREEN), "check": ("?", Fore.YELLOW)}
    for proposal in proposals:
        mark, color = labels[proposal.status]
        if proposal.status == "same" and not args.verbose:
            continue
        say(f" {mark} line {proposal.number:>3}  ({proposal.score:.0f}%)", color)
        print(f"      old: {proposal.old}")
        if proposal.changed:
            print(f"      new: {proposal.new}")
    counts = summary(proposals)
    say(f"\n{counts['updated'] + counts['check']} lines to update ({counts['check']} worth a look), "
        f"{counts['same']} already current", Fore.CYAN)
    if not counts["updated"] + counts["check"]:
        ok("Nothing to update.")
        return 0
    if args.apply:
        changed = pipeline.apply_arabic(recitation, proposals)
        ok(f"Updated {changed} line(s) in {recitation.lines_path.name} "
           f"(old file kept as {recitation.lines_path.name}.bak)")
    else:
        print("Nothing changed yet; add --apply to write these changes.")
    return 0


def cmd_translate(settings: config.Settings, args) -> int:
    """Add translation columns that chapter.csv doesn't have yet."""
    library = Library(settings.recitations_dir)
    recitations = pick_recitations(library, args.words, interactive=sys.stdin.isatty(),
                                   allow_many=args.all)
    languages = [args.language] if args.language else list(settings.languages)
    for language in languages:
        if language not in settings.languages:
            fail(f"'{language}' is not listed under 'languages' in settings.yaml")
            return 1
    for recitation in recitations:
        if not recitation.lines_path.is_file():
            continue
        for language in languages:
            message = pipeline.ensure_translation(settings, recitation, language)
            if message:
                ok(f"{recitation.title}: {message}")
            elif not args.all:
                print(f"{recitation.title}: already has '{language}'")
    return 0 if recitations else 1


def cmd_number(settings: config.Settings, args) -> int:
    library = Library(settings.recitations_dir)
    recitations = pick_recitations(library, args.words, interactive=True,
                                   allow_many=args.all)
    for recitation in recitations:
        if not args.all or args.force:
            ok(f"{recitation.title}: {pipeline.number_verses(settings, recitation)}")
        else:
            message = pipeline.ensure_numbered(settings, recitation)
            if message:
                ok(f"{recitation.title}: {message}")
    return 0 if recitations else 1


def cmd_init(settings: config.Settings, args) -> int:
    library = Library(settings.recitations_dir)
    targets = [r for r in library.find(args.words)
               if not r.lines_path.is_file() or not r.videos_path.is_file()]
    if not targets:
        ok("Every recitation already has chapter.csv and videos.yaml.")
        return 0
    for recitation in targets:
        for message in pipeline.init_recitation(settings, recitation):
            ok(f"{recitation.title}: {message}")
    return 0


def cmd_new(settings: config.Settings, args) -> int:
    recitation = pipeline.new_recitation(settings, args.reciter, args.chapter, args.verses,
                                         Path(args.audio) if args.audio else None)
    ok(f"Created {recitation.folder}")
    print("Next steps:\n"
          "  1. Put the audio in that folder as audio.mp3 (if you did not pass --audio).\n"
          "  2. Split long verses in chapter.csv into lines (leave 'verse' empty on the\n"
          "     extra lines) and adjust the translations to match.\n"
          "  3. Place a marker at the start of every line in Adobe Audition, plus one at\n"
          "     the end, and export them as Markers.csv into the folder.\n"
          "  4. Edit videos.yaml to list the cuts you want, then run:\n"
          f"     python -m qtg check \"{recitation.reciter}\" \"{recitation.chapter.name}\"\n"
          f"     python -m qtg make \"{recitation.reciter}\" \"{recitation.chapter.name}\"")
    return 0


def make_one(settings: config.Settings, recitation: Recitation, spec: VideoSpec,
             args) -> Optional[Path]:
    """Make one video. Returns its path (None for a dry run)."""
    account = settings.account(args.account)
    if getattr(args, "continuous", False):
        spec = dataclasses.replace(spec, cut_on_lines=False)
    ready, messages = pipeline.ensure_ready(settings, recitation)
    for message in messages:
        (ok if ready or message is not messages[-1] else warn)(message)
    if not ready:
        return None
    say(f"\n▶ {recitation.title}  verses {spec.verses_label}  [{account.name}]", Fore.MAGENTA)
    started = time.time()
    prepared = pipeline.prepare(settings, recitation, spec, account, seed=args.seed,
                                plan_file=Path(args.plan) if args.plan else None, log=warn)
    timeline = prepared.timeline
    print(f"  {len(timeline.segments)} lines, {timeline.duration:.1f}s "
          f"(audio {timecode.format(timeline.audio_start)} → {timecode.format(timeline.audio_end)})")
    if args.dry_run:
        per_line = len(prepared.plan.segments) == len(timeline.segments) > 1
        for index, segment in enumerate(timeline.segments):
            clips = ", ".join(Path(u.clip).name for u in prepared.plan.segments[index]) \
                if per_line else ""
            print(f"  line {segment.line.number:>3}  {segment.start:7.2f}-{segment.end:7.2f}"
                  f"  text→{segment.text_end:7.2f}  {clips}")
        if not per_line:
            say("  footage (continuous, not cut at lines):", Fore.CYAN)
            at = 0.0
            for use in prepared.plan.segments[0]:
                print(f"    {at:7.2f}-{at + use.duration:7.2f}  {Path(use.clip).name}")
                at += use.duration
        return None

    from .render import RenderJob, render

    prepared.output.parent.mkdir(parents=True, exist_ok=True)
    plan_path = prepared.output.with_suffix(".plan.json")
    prepared.plan.made = pipeline.made_info(
        settings, recitation, spec, account, continuous=getattr(args, "continuous", False),
        preview=args.preview, keep_duration=getattr(args, "keep_duration", False))
    prepared.plan.save(plan_path)
    job = RenderJob(
        account=account, timeline=timeline, plan=prepared.plan,
        audio_path=recitation.audio_path, chapter=recitation.chapter.number,
        reciter=recitation.display_reciter, root=settings.root,
        output=prepared.output, preview=args.preview,
    )
    try:
        render(job, pipeline.clip_probe(settings))
    except KeyboardInterrupt:
        # Ctrl+C: don't leave a half-written video (and its plan) behind.
        for path in (prepared.output, plan_path,
                     prepared.output.with_name(prepared.output.stem + ".temp-audio.m4a")):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    ok(f"✓ {prepared.output}  ({time.time() - started:.0f}s)")
    if not getattr(args, "keep_duration", False):
        shorten_metadata(account, prepared.output)
    command = remake_command(recitation, spec, args)
    print("  same video, new footage:")
    print("    python -m qtg make --again")
    print(f"    {command}")
    print("  same video, same footage:")
    print(f"    {command} --plan \"{plan_path}\"")
    return prepared.output


LAST_MAKE_FILE = "last_make.json"


def remake_command(recitation: Recitation, spec: VideoSpec, args) -> str:
    """The command that makes this video again (with new random footage)."""
    parts = ["python -m qtg make", f'"{recitation.reciter}"', f'"{recitation.folder.name}"',
             spec.verses_label]
    if spec.name:
        parts.append(f'--name "{spec.name}"')
    if args.account:
        parts.append(f"--account {args.account}")
    if getattr(args, "continuous", False):
        parts.append("--continuous")
    return " ".join(parts)


def save_last_make(settings: config.Settings, recitation: Recitation, specs: list[VideoSpec],
                   args) -> None:
    data = {
        "folder": recitation.folder.relative_to(settings.recitations_dir).as_posix(),
        "videos": [{"first": s.first_verse, "last": s.last_verse, "name": s.name} for s in specs],
        "account": args.account,
        "continuous": bool(getattr(args, "continuous", False)),
    }
    try:
        settings.cache_dir.mkdir(parents=True, exist_ok=True)
        (settings.cache_dir / LAST_MAKE_FILE).write_text(json.dumps(data, indent=1),
                                                         encoding="utf-8")
    except OSError as error:
        warn(f"Could not remember this choice for --again: {error}")


def load_last_make(settings: config.Settings, args) -> tuple[Optional[Recitation], list[VideoSpec]]:
    path = settings.cache_dir / LAST_MAKE_FILE
    if not path.is_file():
        fail("Nothing to repeat yet: make a video first, then use --again.")
        return None, []
    data = json.loads(path.read_text(encoding="utf-8"))
    folder = settings.recitations_dir / data["folder"]
    if not folder.is_dir():
        fail(f"The last recitation no longer exists: {folder}")
        return None, []
    recitation = Recitation(folder)
    # Flags given now win over the remembered ones.
    args.account = args.account or data.get("account")
    args.continuous = args.continuous or data.get("continuous", False)
    folder_timing = {k: recitation.config[k] for k in TIMING_KEYS if k in recitation.config}
    specs = []
    for wanted in data["videos"]:
        match = [s for s in recitation.videos
                 if (s.first_verse, s.last_verse, s.name) == (wanted["first"], wanted["last"],
                                                              wanted.get("name"))]
        specs.append(match[0] if match else
                     VideoSpec(wanted["first"], wanted["last"], timing=folder_timing))
    return recitation, specs


def shorten_metadata(account: config.Account, video: Path, seconds: Optional[float] = None,
                     force: bool = False) -> bool:
    """Lower the duration in the MP4 header of long videos (see mp4meta)."""
    from . import mp4meta

    target = seconds if seconds is not None else account.video.metadata_duration
    if target is None:
        return False
    real = mp4meta.stream_seconds(video)
    if real < account.video.metadata_duration_from and not force:
        return False
    old, new = mp4meta.set_duration(video, target)
    print(f"  header duration {old:.1f}s → {new:.1f}s (real length {real:.1f}s, unchanged)")
    return True


def cmd_shorten(settings: config.Settings, args) -> int:
    from . import upload

    video = Path(args.file) if args.file else upload.latest_video(settings.output_dir)
    if video is None or not video.is_file():
        fail(f"Video not found: {args.file}" if args.file else "No videos in output yet")
        return 1
    name = args.account or (video.parent.name if video.parent.name.lower() in settings.accounts
                            else None)
    account = settings.account(name)
    if args.restore:
        from . import mp4meta

        real = mp4meta.stream_seconds(video)
        old, new = mp4meta.set_duration(video, real)
        ok(f"{video.name}: header duration {old:.1f}s → {new:.1f}s (restored)")
        return 0
    if not shorten_metadata(account, video, args.seconds, force=args.seconds is not None):
        warn(f"{video.name} is shorter than {account.video.metadata_duration_from:.0f}s "
             "(or shortening is off for this account); left as is. Use --seconds to force.")
    return 0


def cmd_count(settings: config.Settings, args) -> int:
    """Change how often 'make --random' thinks a video was made."""
    from . import randomizer

    account = settings.account(args.account).name
    history = randomizer.History(settings.history_file)
    if args.undo:
        undone = history.undo()
        if undone:
            ok(f"Took back one count of {undone[1]}  [{undone[0]}]: "
               f"now {history.count(*undone)}x")
        else:
            warn("Nothing to undo.")
        return 0
    if args.reset_all:
        removed = sum(history.data.pop(account, {}).values())
        history.save()
        ok(f"Cleared all counts for '{account}' ({removed} in total)")
        return 0
    library = Library(settings.recitations_dir)
    words, verses = split_query(args.words)
    interactive = sys.stdin.isatty()
    recitations = pick_recitations(library, words, interactive)
    if not recitations:
        return 1
    specs = pick_videos(recitations[0], verses, interactive, False, args.name)
    if not specs:
        return 1
    key = randomizer.video_key(recitations[0], specs[0], settings.recitations_dir)
    if args.never or args.allow:
        history.set_never(key, bool(args.never))
        ok(f"{key}: " + ("never picked at random any more (all accounts)" if args.never
                         else "can be picked at random again"))
        return 0
    before = history.count(account, key)
    if args.set is not None:
        history.set(account, key, args.set)
    elif args.add is not None:
        history.set(account, key, before + args.add)
    after = history.count(account, key)
    ok(f"{key}  [{account}]: {before}x" + (f" → {after}x" if after != before else ""))
    return 0


def cmd_make(settings: config.Settings, args) -> int:
    random_pick = None
    if args.again:
        recitation, specs = load_last_make(settings, args)
        if not recitation:
            return 1
    elif getattr(args, "random", False):
        random_pick = pick_random(settings, args)
        recitation, specs = random_pick.recitation, [random_pick.spec]
    else:
        library = Library(settings.recitations_dir)
        words, verses = split_query(args.words)
        interactive = sys.stdin.isatty() and not args.no_input
        recitations = pick_recitations(library, words, interactive)
        if not recitations:
            return 1
        recitation = recitations[0]
        specs = pick_videos(recitation, verses, interactive, args.all, args.name)
        if not specs:
            return 1
    save_last_make(settings, recitation, specs, args)
    reviewing = (settings.upload.review and not args.no_review and not args.dry_run
                 and not args.no_input and sys.stdin.isatty())
    failures = 0
    for spec in specs:
        made: list[Path] = []
        counts = random_pick is not None and not args.no_track
        while True:
            try:
                video = make_one(settings, recitation, spec, args)
                if video:
                    made.append(video)
            except Exception as error:  # noqa: BLE001 - report and continue with the next video
                failures += 1
                fail(f"✗ {recitation.title} {spec.verses_label}: {error}")
                if args.debug:
                    raise
                break
            if not (reviewing and video):
                break
            answer = review(settings, settings.account(args.account), video, countable=counts)
            if answer == "uncounted":
                counts = False
                say("  not counted", Fore.CYAN)
            if answer != "again":
                break
            args.plan, args.seed = None, None  # new footage next time
        kept = any(v.is_file() for v in made)
        account = settings.account(args.account).name
        if counts and kept:
            # Counted once per pick, and only if a video of it was kept.
            count_video(settings, account, random_pick.key)
        elif random_pick is None and kept and reviewing:
            # A video made by hand: only counted if you say so.
            key = listed_key(settings, recitation, spec)
            if key and ask_yes_no(f"Count it in the random history for '{account}'?"):
                count_video(settings, account, key)
    return 1 if failures else 0


def listed_key(settings: config.Settings, recitation: Recitation,
               spec: VideoSpec) -> Optional[str]:
    """The random-history key of a video, if --random could pick it (i.e. it is
    listed in videos.yaml, or is the whole recitation when there is no list)."""
    from . import randomizer

    identity = (spec.first_verse, spec.last_verse, spec.name)
    if any((s.first_verse, s.last_verse, s.name) == identity for s in recitation.videos):
        return randomizer.video_key(recitation, spec, settings.recitations_dir)
    return None


def count_video(settings: config.Settings, account: str, key: str) -> None:
    from . import randomizer

    history = randomizer.History(settings.history_file)
    history.record(account, key)
    say(f"  counted for '{account}': made {history.count(account, key)}x"
        "   (undo: python -m qtg count --undo)", Fore.CYAN)


def ask_yes_no(question: str) -> bool:
    try:
        return input(f"{question}  [y/N]: ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def pick_random(settings: config.Settings, args):
    from . import randomizer

    library = Library(settings.recitations_dir)
    words, _ = split_query(args.words)
    pool = randomizer.candidates(library.find(words), settings.recitations_dir)
    if not pool:
        raise ValueError(f"No videos match: {' '.join(words)}")
    account = settings.account(args.account).name
    history = randomizer.History(settings.history_file)
    if args.no_track:
        allowed = randomizer.allowed(pool, history)  # "never pick" still applies
        if not allowed:
            raise ValueError("Every matching video is set to 'never pick'")
        choice = random.choice(allowed)  # every other video the same chance
    else:
        choice = randomizer.pick(pool, history, account,
                                 repeat_chance=settings.random_repeat_chance / 100)
    never = sum(history.count(account, c.key) == 0 for c in pool)
    excluded = sum(history.is_never(c.key) for c in pool)
    say(f"Random pick: {choice.key}", Fore.CYAN)
    print(f"  made {history.count(account, choice.key)}x before for '{account}'; "
          f"{never} of {len(pool)} videos never made"
          + (f"; {excluded} set to never pick" if excluded else "")
          + ("  (--no-track: picked with equal chances, not counted)" if args.no_track else ""))
    return choice


def cmd_stats(settings: config.Settings, args) -> int:
    from . import randomizer

    library = Library(settings.recitations_dir)
    pool = randomizer.candidates(library.find(args.words), settings.recitations_dir)
    history = randomizer.History(settings.history_file)
    account = settings.account(args.account).name
    weights = randomizer.weights(pool, history, account, settings.random_repeat_chance / 100)
    total = sum(weights) or 1
    counts = [history.count(account, c.key) for c in pool]
    excluded = [c for c in pool if history.is_never(c.key)]
    say(f"Random videos for '{account}': {len(pool)} videos, {sum(counts)} made", Fore.CYAN)
    pickable = [n for n, c in zip(counts, pool) if not history.is_never(c.key)]
    for times in sorted(set(pickable)):
        n = pickable.count(times)
        chance = sum(w for w, c, p in zip(weights, counts, pool)
                     if c == times and not history.is_never(p.key)) / total
        print(f"  made {times}x: {n:>4} videos   ({chance:.0%} chance the next pick is one of these)")
    if excluded:
        print(f"  never pick: {len(excluded):>3} videos   (0%; 'count <words> <verses> --allow' to undo)")
    if args.list:
        for count, candidate in sorted(zip(counts, pool), key=lambda x: (-x[0], x[1].key)):
            never = "   [never pick]" if history.is_never(candidate.key) else ""
            print(f"  {count:>3}x  {candidate.key}{never}")
    return 0


def review(settings: config.Settings, account: config.Account, video: Path,
           countable: bool = False) -> str:
    """Ask what to do with a new video. Returns 'again', 'done' or 'uncounted'
    (done, but a random pick shouldn't count; only offered when `countable`).

    The video only plays when you ask for it ([p]), unless upload.autoplay is on;
    the terminal beeps when the video is ready so you notice it.
    """
    from . import upload

    if settings.upload.beep:
        print("\a", end="", flush=True)  # terminal beep
    if settings.upload.autoplay:
        upload.play(video)
    deleted = False
    while True:
        if deleted:
            options = "[a] again with new footage  [Enter] done"
        else:
            options = "[p] play  [u] upload  [a] again with new footage  [d] delete  [Enter] done"
            if countable:
                options += "  [n] done, don't count it"
        try:
            answer = input(f"Happy with it?  {options}: ").strip().lower()
        except EOFError:
            return "done"
        if answer == "p" and not deleted:
            upload.play(video)
            continue
        if answer in ("", "q"):
            return "done"
        if answer == "n" and countable and not deleted:
            return "uncounted"
        if answer == "a":
            return "again"
        if answer == "u" and not deleted:
            try:
                profile = upload.open_upload_page(settings.upload, account, video)
                ok(f"Opened the upload page in Brave profile '{profile.name}'"
                   + (" and the video in Explorer" if settings.upload.show_file else ""))
                report_caption(settings, video)
            except (FileNotFoundError, config.ConfigError) as error:
                fail(str(error))
                continue
            return "done"
        if answer == "d" and not deleted:
            for path in (video, video.with_suffix(".plan.json")):
                try:
                    path.unlink(missing_ok=True)
                except OSError as error:  # e.g. still open in the video player
                    fail(f"Could not delete {path.name}: {error} (close the player and try again)")
                    break
            else:
                deleted = True
                ok("Deleted.")
            continue
        warn(f"'{answer}' is not one of the options")


def clip_folder(settings: config.Settings, name: Optional[str]) -> Path:
    """A clip folder from a name ('anime' = assets/background_clips/anime) or path.
    Default: the first clip folder of the default account."""
    if not name:
        return settings.account(None).clips[0]
    path = Path(name)
    if path.is_absolute() or path.is_dir():
        return path.resolve()
    return settings.root / "assets" / "background_clips" / name


def cmd_harvest(settings: config.Settings, args) -> int:
    """Find usable background footage in movies and cut it into clips."""
    from . import harvest

    hs = dataclasses.replace(settings.harvest, **{
        key: value for key, value in (
            ("min_length", args.min_length), ("max_length", args.max_length),
            ("min_motion", args.min_motion), ("people_threshold", args.people),
        ) if value is not None})
    folder = clip_folder(settings, args.to or args.accept)
    if args.accept:
        moved, problems = harvest.accept(folder)
        for problem in problems:
            fail(f"  {problem}")
        ok(f"Moved {len(moved)} clip(s) into {folder}")
        if problems:
            warn("Close the files that are still open and run this again for the rest.")
        return 1 if problems else 0
    if not args.movies:
        fail("Give one or more movie files, or --accept <folder>")
        return 1
    movies = [Path(m) for m in args.movies]
    for movie in movies:
        if not movie.is_file():
            fail(f"Not found: {movie}")
            return 1

    for movie in movies:
        name = args.name if args.name and len(movies) == 1 else movie.stem
        say(f"\n▶ {movie.name}", Fore.MAGENTA)
        started = time.time()
        analysis = harvest.analyze(movie, hs, settings.cache_dir, progress=progress_bar(started),
                                   use_cache=not args.reanalyze, people=not args.no_people,
                                   log=print)
        print()
        selection = harvest.select(analysis, hs)
        pieces = selection.pieces
        total = sum(p.duration for p in pieces)
        cropped = sum(p.cropped for p in pieces)
        say(f"  {selection.shots} shots → {len(pieces)} clips, {total / 60:.1f} min of footage"
            + (f" ({cropped} cropped to the side without people)" if cropped else ""), Fore.CYAN)
        if selection.rejected:
            reasons = ", ".join(f"{n} {reason}" for reason, n in
                                sorted(selection.rejected.items(), key=lambda x: -x[1]))
            print(f"  shots left out: {reasons}")
        if args.list or not pieces:
            for piece in pieces:
                print(f"    {harvest.format_time(piece.start):>9}  {piece.duration:5.1f}s"
                      f"  motion {piece.motion * 100:5.2f}  people {piece.people:.2f}"
                      + ("" if not piece.cropped else f"  crop {piece.regions}"))
            continue
        review = folder / harvest.REVIEW_FOLDER
        waiting = harvest.pending_from(review, movie)
        if waiting and not args.replace:
            fail(f"  {len(waiting)} clip(s) of this movie are still waiting in {review}.\n"
                 f"  Accept them first (python -m qtg harvest --accept \"{folder}\"), or add "
                 "--replace to cut them again.")
            continue
        if harvest.next_number([folder], name) > 1 and not args.replace:
            fail(f"  {folder} already has clips named '{name} (…)'; this movie was probably "
                 "harvested before.\n  Add --replace to cut it again anyway (new numbers), or "
                 "--name to use another name.")
            continue
        for path in waiting:
            path.unlink(missing_ok=True)
        exported = harvest.export(movie, analysis, pieces, folder, name, hs,
                                  progress=lambda done, count, path: print(
                                      f"\r  cutting {done}/{count}  {path.name:<60}",
                                      end="", flush=True))
        print()
        ok(f"✓ {len(exported)} clips in {review}  ({time.time() - started:.0f}s)")

    review = folder / harvest.REVIEW_FOLDER
    page = review / "review.html"
    if page.is_file() and not args.list:
        print(f"  review them: {page}")
        print("  delete the ones you don't want, then move the rest into the clip folder with:")
        print(f"    python -m qtg harvest --accept \"{args.to or folder}\"")
        if not args.no_open:
            import os

            os.startfile(page)  # noqa: S606 - opens the local review page
    return 0


def progress_bar(started: float):
    def show(done: int, total: int):
        total = max(total, done, 1)
        fraction = done / total
        elapsed = time.time() - started
        left = elapsed / fraction - elapsed if fraction > 0.01 else 0
        bar = "█" * int(fraction * 30)
        print(f"\r  analyzing {bar:<30} {fraction:4.0%}  "
              f"{timecode.format(left).split('.')[0] if left else '':>8} left ", end="", flush=True)
    return show


def cmd_gui(settings: config.Settings, args) -> int:
    from .gui.app import run

    return run(settings, use_browser=args.browser, port=args.port, serve_only=args.serve)


def show_error_box(error: BaseException) -> None:
    """Without a console nobody sees printed errors: log it and show a message box."""
    import ctypes
    import traceback
    from datetime import datetime

    print(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] start-up failed")
    traceback.print_exception(error)
    message = f"Qur'an TikTok Generator could not start:\n\n{error}\n\nDetails: {LOG_FILE}"
    ctypes.windll.user32.MessageBoxW(None, message, "Qur'an TikTok Generator", 0x10)


def cmd_upload(settings: config.Settings, args) -> int:
    from . import upload

    video = Path(args.file) if args.file else upload.latest_video(settings.output_dir)
    if video is None or not video.is_file():
        fail(f"Video not found: {args.file}" if args.file else
             f"No videos in {settings.output_dir} yet")
        return 1
    name = args.account
    if not name and video.parent.name.lower() in settings.accounts:
        name = video.parent.name  # output/<account>/video.mp4
    account = settings.account(name)
    profile = upload.open_upload_page(settings.upload, account, video)
    ok(f"Opened the upload page in Brave profile '{profile.name}' for {video.name}")
    report_caption(settings, video)
    return 0


def report_caption(settings: config.Settings, video: Path) -> None:
    from . import upload

    try:
        text = upload.copy_caption(settings.upload, video)
    except OSError as error:
        warn(f"Could not copy the caption: {error}")
        return
    if text:
        ok(f"Caption copied, paste it with Ctrl+V:  {text}")


def print_usable_clips(settings: config.Settings) -> None:
    """How many background clips are long enough at the minimum clip length."""
    from . import clip_lengths

    video = settings.account(None).video
    def progress(done, total):
        if total and (done % 25 == 0 or done == total):
            print(f"\r  measuring clip lengths {done}/{total}", end="", flush=True)
    measured = clip_lengths.measure(settings, only_cached=True)
    if any(length is None for m in measured for length in m["lengths"]):  # measure the rest once
        measured = clip_lengths.measure(settings, progress=progress)
        print("\r" + " " * 40 + "\r", end="")
    say(f"  Clips at least {video.min_clip_duration:g}s long"
        + (f" at {video.clip_speed:g}× speed" if video.clip_speed != 1 else "") + ":", Fore.CYAN)
    for row in clip_lengths.counts(measured, video.min_clip_duration, video.clip_speed):
        print(f"    {row['folder']:<22} {row['usable']:>4} of {row['total']:<4} usable   "
              f"({', '.join(row['accounts'])})")


def cmd_settings(settings: config.Settings, args) -> int:
    """List the global settings, or change one: qtg settings min_clip_duration 1.5"""
    from . import settings_editor as se

    path = Path(args.settings)
    if args.reset:
        changes = se.reset_changes(settings, [args.key] if args.key else None, path)
        if not changes:
            ok("Already at the default." if args.key else "Every setting is already at its default.")
            return 0
        if not args.key:
            for key, value in changes.items():
                print(f"  {key} → {se.yaml_scalar(value)}")
            if not ask_yes_no(f"Reset these {len(changes)} settings to their defaults?"):
                return 0
        for key, old, new in se.save(changes, settings, path):
            ok(f"{key}: {se.yaml_scalar(old)} → {se.yaml_scalar(new)} (default)")
        print(f"  previous file kept as {path.name}.bak")
        return 0
    if args.key and args.value is None:
        setting = se.find(args.key, settings)
        item = next(i for sec in se.current_values(settings, path) for i in sec["settings"]
                    if i["key"] == setting.key)
        print(f"{setting.key} = {se.yaml_scalar(item['value'])}{(' ' + setting.unit) if setting.unit else ''}")
        print(f"  {setting.label}: {setting.help}")
        if setting.has_default:
            print(f"  default: {se.yaml_scalar(setting.default)}  (reset: python -m qtg settings "
                  f"{args.key} --reset)")
        if setting.key in ("defaults.video.min_clip_duration", "defaults.video.clip_speed"):
            print_usable_clips(settings)
        if setting.choices:
            print(f"  choices: {', '.join(map(str, setting.choices))}")
        return 0
    if args.key:
        for key, old, new in se.save({args.key: args.value}, settings, path):
            ok(f"{key}: {se.yaml_scalar(old)} → {se.yaml_scalar(new)}  (previous file kept as "
               f"{path.name}.bak)")
            setting = se.find(key, settings)
            overridden = [name for sec in se.current_values(config.load(path), path) for i in sec["settings"]
                          if i["key"] == key for name in i["overridden_by"]]
            if overridden:
                warn(f"  note: overridden for {', '.join(overridden)} in settings.yaml (accounts)")
            if setting.path[0] == "defaults":
                print("  applies to new videos, for every account that doesn't override it")
            if key in ("defaults.video.min_clip_duration", "defaults.video.clip_speed"):
                print_usable_clips(config.load(path))
        return 0
    for section in se.current_values(settings, path):
        say(section["title"], Fore.CYAN)
        for item in section["settings"]:
            value = (item["null_label"] if item["value"] is None else
                     se.yaml_scalar(item["value"]) + (f" {item['unit']}" if item["unit"] else ""))
            note = f"   (overridden by {', '.join(item['overridden_by'])})" if item["overridden_by"] else ""
            if item["has_default"] and not item["is_default"]:
                default = item["null_label"] if item["default"] is None else se.yaml_scalar(item["default"])
                note = f"   (default: {default})" + note
            print(f"  {item['key']:<40} {value:<14} {item['label']}{note}")
    print("\nChange one:  python -m qtg settings <name> <value>   (e.g. min_clip_duration 1.5;"
          " 'off' for an empty value)")
    return 0


def cmd_profiles(settings: config.Settings, args) -> int:
    from . import upload

    browser = upload.find_browser(settings.upload.browser)
    profiles = upload.list_profiles(browser)
    say(f"Profiles of {browser}:", Fore.CYAN)
    for profile in profiles:
        print(f"  {profile.name:<30} ({profile.folder})")
    say("Accounts:", Fore.CYAN)
    for account in settings.accounts.values():
        try:
            found = upload.resolve_profile(account, profiles)
            print(f"  {account.name:<30} -> {found.name}")
        except config.ConfigError:
            print(f"  {account.name:<30} -> (no profile: set browser_profile in settings.yaml)")
    return 0


def cmd_batch(settings: config.Settings, args) -> int:
    """Each non-empty line of the file is a 'make' query, e.g. 'mossad ankabut 54-57'."""
    path = Path(args.file)
    queries = [l.split("#")[0].strip() for l in path.read_text(encoding="utf-8").splitlines()]
    queries = [q for q in queries if q]
    failures = 0
    for query in queries:
        sub = argparse.Namespace(**{**vars(args), "words": query.split(), "all": False,
                                    "no_input": True, "name": None, "again": False,
                                    "no_review": True})
        tokens = query.split()
        if "--account" in tokens:
            i = tokens.index("--account")
            sub.account = tokens[i + 1]
            sub.words = tokens[:i] + tokens[i + 2:]
        failures += cmd_make(settings, sub) != 0
    say(f"\n{len(queries) - failures}/{len(queries)} done", Fore.RED if failures else Fore.GREEN)
    return 1 if failures else 0


# --------------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="qtg", description="Qur'an TikTok generator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="examples:\n"
               "  python -m qtg make                         pick interactively\n"
               "  python -m qtg make mossad ankabut 54-57    by search words + verses\n"
               "  python -m qtg make luhaidan waqiah --all   every video of a recitation\n"
               "  python -m qtg new \"Fatih Seferagic\" 67 1-30 --audio C:/Downloads/mulk.mp3\n"
               "  python -m qtg check --text                 validate everything",
    )
    p.add_argument("--settings", default=str(config.SETTINGS_FILE), help="settings file")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("list", help="list recitations and their videos")
    c.add_argument("words", nargs="*", help="search words (reciter, surah)")
    c.set_defaults(func=cmd_list)

    c = sub.add_parser("show", help="show the lines, timings and videos of a recitation")
    c.add_argument("words", nargs="*")
    c.set_defaults(func=cmd_show)

    c = sub.add_parser("check", help="validate recitations (markers, lines, videos)")
    c.add_argument("words", nargs="*")
    c.add_argument("--text", action="store_true", help="also compare the Arabic with the Qur'an text")
    c.add_argument("-q", "--quiet", action="store_true", help="only show errors")
    c.add_argument("--fix", action="store_true", help="fill in missing verse numbers")
    c.set_defaults(func=cmd_check)

    c = sub.add_parser("gui", help="open the app window")
    c.add_argument("--browser", action="store_true", help="open it in Brave/your browser instead")
    c.add_argument("--port", type=int, default=0, help="fixed port (default: any free one)")
    c.add_argument("--serve", action="store_true", help="only run the server, open no window")
    c.set_defaults(func=cmd_gui)

    c = sub.add_parser("upload", help="open the TikTok upload page in the account's Brave profile")
    c.add_argument("file", nargs="?", help="video to upload (default: the newest one)")
    c.add_argument("-a", "--account", help="account (default: from the video's folder)")
    c.set_defaults(func=cmd_upload)

    c = sub.add_parser("count", help="show or change how often --random made a video")
    c.add_argument("words", nargs="*", help="search words and verses, like 'make'")
    c.add_argument("-a", "--account", help="account (default: the default account)")
    c.add_argument("--name", help="video name, when several have the same verses")
    group = c.add_mutually_exclusive_group()
    group.add_argument("--set", type=int, help="set the count to this number")
    group.add_argument("--add", type=int, help="add to the count (negative to subtract)")
    group.add_argument("--reset-all", action="store_true", help="clear every count of the account")
    group.add_argument("--never", action="store_true",
                       help="never pick this video at random (any account); make it by hand only")
    group.add_argument("--allow", action="store_true", help="undo --never")
    group.add_argument("--undo", action="store_true",
                       help="take back the most recently counted random video (repeatable)")
    c.set_defaults(func=cmd_count)

    c = sub.add_parser("shorten", help="set the duration in a video's header (TikTok workaround)")
    c.add_argument("file", nargs="?", help="video (default: the newest one)")
    c.add_argument("-a", "--account", help="account whose setting to use")
    c.add_argument("--seconds", type=float, help="duration to write (default: the account setting)")
    c.add_argument("--restore", action="store_true", help="put the real duration back")
    c.set_defaults(func=cmd_shorten)

    c = sub.add_parser("stats", help="how often 'make --random' made each video")
    c.add_argument("words", nargs="*")
    c.add_argument("-a", "--account", help="account (default: the default account)")
    c.add_argument("--list", action="store_true", help="list every video with its count")
    c.set_defaults(func=cmd_stats)

    c = sub.add_parser(
        "harvest", help="find background footage in a movie and cut it into clips",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="examples:\n"
               "  python -m qtg harvest \"F:/movies/Film.mp4\" --to anime   cut clips into anime/_review\n"
               "  python -m qtg harvest \"F:/movies/Film.mp4\" --list       only show what it would cut\n"
               "  python -m qtg harvest --accept anime                     move the reviewed clips in\n"
               "Defaults for the thresholds are under 'harvest:' in settings.yaml.")
    c.add_argument("movies", nargs="*", help="movie file(s)")
    c.add_argument("--to", help="clip folder: a name in assets/background_clips or a path "
                                "(default: the default account's first clip folder)")
    c.add_argument("--accept", metavar="FOLDER",
                   help="move the clips left in FOLDER/_review into FOLDER")
    c.add_argument("--name", help="file name for the clips (default: the movie's name)")
    c.add_argument("--list", action="store_true", help="show the clips it found, cut nothing")
    c.add_argument("--replace", action="store_true",
                   help="cut a movie again: replaces its clips waiting in _review, and allows "
                        "it when the clip folder already has clips of it")
    c.add_argument("--reanalyze", action="store_true", help="ignore the cached analysis")
    c.add_argument("--no-people", action="store_true",
                   help="don't look for people (no CLIP; much faster, more to delete)")
    c.add_argument("--min-length", type=float, help="shortest clip in seconds")
    c.add_argument("--max-length", type=float, help="longer stretches are split")
    c.add_argument("--min-motion", type=float,
                   help="least motion to keep a shot (picture widths per second)")
    c.add_argument("--people", type=float, help="person threshold 0-1 (lower = stricter)")
    c.add_argument("--no-open", action="store_true", help="don't open the review page")
    c.set_defaults(func=cmd_harvest)

    c = sub.add_parser("settings", help="show or change global settings (e.g. min_clip_duration)")
    c.add_argument("key", nargs="?", help="setting name, e.g. min_clip_duration")
    c.add_argument("value", nargs="?", help="new value ('off' for an empty value)")
    c.add_argument("--reset", action="store_true",
                   help="back to the default (this setting, or all settings when no name is given)")
    c.set_defaults(func=cmd_settings)

    c = sub.add_parser("profiles", help="list Brave profiles and which account uses which")
    c.set_defaults(func=cmd_profiles)

    c = sub.add_parser("arabic", help="update old Arabic text in chapter.csv, keeping your splits")
    c.add_argument("words", nargs="*", help="search words (with --old: limit the search)")
    c.add_argument("--old", action="store_true", help="list every recitation with the older text")
    c.add_argument("--apply", action="store_true", help="write the changes (a .bak copy is kept)")
    c.add_argument("-v", "--verbose", action="store_true", help="also show unchanged lines")
    c.set_defaults(func=cmd_arabic)

    c = sub.add_parser("translate", help="add a missing translation column to chapter.csv")
    c.add_argument("words", nargs="*")
    c.add_argument("-l", "--language", help="language code from settings.yaml (default: all)")
    c.add_argument("--all", action="store_true", help="every matching recitation")
    c.set_defaults(func=cmd_translate)

    c = sub.add_parser("number", help="fill in the verse numbers of chapter.csv automatically")
    c.add_argument("words", nargs="*")
    c.add_argument("--all", action="store_true",
                   help="every matching recitation that has no verse numbers yet")
    c.add_argument("--force", action="store_true", help="with --all: renumber even numbered ones")
    c.set_defaults(func=cmd_number)

    c = sub.add_parser("init", help="create chapter.csv / videos.yaml for new folders")
    c.add_argument("words", nargs="*")
    c.set_defaults(func=cmd_init)

    c = sub.add_parser("new", help="create a new recitation folder")
    c.add_argument("reciter", help="reciter name, e.g. \"Fatih Seferagic\" (or Unknown)")
    c.add_argument("chapter", help="chapter number or name, e.g. 67 or mulk")
    c.add_argument("verses", help="verses in the audio, e.g. 1-30")
    c.add_argument("--audio", help="audio file to copy into the folder")
    c.set_defaults(func=cmd_new)

    for name, helptext in (("make", "render video(s)"), ("batch", "render every query in a file")):
        c = sub.add_parser(name, help=helptext)
        if name == "make":
            c.add_argument("words", nargs="*", help="search words and optionally verses, e.g. 54-57")
            c.add_argument("--all", action="store_true", help="make every video of the recitation")
            c.add_argument("--name", help="pick the video with this name from videos.yaml")
            c.add_argument("--keep-duration", action="store_true",
                           help="don't lower the header duration of long videos")
            c.add_argument("--no-review", action="store_true",
                           help="don't play the video and ask to upload it afterwards")
            c.add_argument("--random", action="store_true",
                           help="pick a random video, favouring ones made least often "
                                "(search words narrow it down)")
            c.add_argument("--no-track", action="store_true",
                           help="with --random: every video has the same chance and the "
                                "history is neither used nor updated")
            c.add_argument("--again", action="store_true",
                           help="repeat the last video you made (new random footage)")
            c.add_argument("--no-input", action="store_true", help="never ask questions")
            c.set_defaults(func=cmd_make)
        else:
            c.add_argument("file", help="text file with one query per line")
            c.set_defaults(func=cmd_batch)
        c.add_argument("-a", "--account", help="account from settings.yaml")
        c.add_argument("--seed", type=int, help="random seed for the background choice")
        c.add_argument("--continuous", action="store_true",
                       help="don't start new footage at every line (overrides cut_on_lines)")
        c.add_argument("--plan", help="reuse the background of a previous .plan.json")
        c.add_argument("--preview", action="store_true", help="fast, lower quality encode")
        c.add_argument("--dry-run", action="store_true", help="show the timeline, don't render")
        c.add_argument("--debug", action="store_true", help="show full errors")
    return p


def main(argv: Optional[list[str]] = None) -> int:
    if not WINDOWLESS:
        return _main(argv)
    try:
        return _main(argv)
    except SystemExit:
        raise
    except BaseException as error:  # noqa: BLE001 - see show_error_box
        show_error_box(error)
        return 1


def _main(argv: Optional[list[str]] = None) -> int:
    if not WINDOWLESS:
        just_fix_windows_console()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    args = parser().parse_args(argv)
    try:
        settings = config.load(Path(args.settings))
        if args.command in ("make", "batch", "gui") and not getattr(args, "dry_run", False):
            from .render import configure_imagemagick

            configure_imagemagick(settings.imagemagick)
        return args.func(settings, args)
    except KeyboardInterrupt:
        fail("\nCancelled")
        return 130
    except (config.ConfigError, ValueError, FileNotFoundError, ConnectionError) as error:
        if getattr(args, "debug", False) or WINDOWLESS:
            raise
        fail(f"Error: {error}")
        return 1
