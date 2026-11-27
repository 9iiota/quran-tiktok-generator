import random
from pathlib import Path

import pytest

from qtg import config, timecode
from qtg.background import ClipInfo, ClipPool, Plan, plan_random_clips
from qtg.library import Recitation, VideoSpec, parse_verses, read_lines, write_lines
from qtg.markers import Boundary, Marker, read_markers, to_boundaries
from qtg.numbering import number_lines
from qtg.timeline import TimelineError, build_timeline, check_alignment, line_range

AUDITION_EXPORT = (
    "﻿Name\tStart\tDuration\tTime Format\tType\tDescription\r\n"
    "Marker 01\t0:00.603\t0:00.000\tdecimal\tCue\t\r\n"
    "CD Track 01\t0:07.653\t0:00.000\tdecimal\tTrack\t\r\n"
    "Marker 26\t0:12.000\t0:00.000\tdecimal\tSubclip\t\r\n"
    "Marker 02\t0:14.467\t0:00.000\tdecimal\tCue\t\r\n"
    "Marker 03\t1:04.485\t0:00.000\tdecimal\tCue\t\r\n"
)

CHAPTER_CSV = (
    "verse,ar,en\n"
    "55:35,first a,First A\n"
    ",first b,First B\n"
    "55:36,second,Second\n"
    "\n"
)


# -- timecode ---------------------------------------------------------------

@pytest.mark.parametrize("text, seconds", [
    ("0:00.603", 0.603), ("04:10.000", 250.0), ("1:04.485", 64.485),
    ("1:02:03.250", 3723.25), ("12.5", 12.5),
])
def test_parse_timecode(text, seconds):
    assert timecode.parse(text) == pytest.approx(seconds)


def test_format_timecode_round_trips_past_an_hour():
    assert timecode.format(3723.25) == "1:02:03.250"
    assert timecode.format(64.485) == "1:04.485"
    assert timecode.format(-1) == "0:00.000"


# -- markers ----------------------------------------------------------------

def test_read_audition_markers(tmp_path):
    path = tmp_path / "Markers.csv"
    path.write_bytes(AUDITION_EXPORT.encode("utf-8"))
    markers = read_markers(path)
    assert [m.time for m in markers] == [0.603, 7.653, 12.0, 14.467, 64.485]
    assert markers[2].kind == "subclip"


def test_subclip_marker_becomes_a_text_gap():
    boundaries = to_boundaries([Marker(14.467), Marker(0.603), Marker(12.0, "subclip"), Marker(20)])
    assert boundaries == [Boundary(0.603), Boundary(14.467, 12.0), Boundary(20)]
    assert boundaries[1].text_end == 12.0


# -- lines ------------------------------------------------------------------

def test_read_lines(tmp_path):
    path = tmp_path / "chapter.csv"
    path.write_text(CHAPTER_CSV, encoding="utf-8")
    lines, languages = read_lines(path, 55)
    assert languages == ["en"]
    assert [(l.number, l.verse, l.starts_verse) for l in lines] == [
        (1, 35, True), (2, 35, False), (3, 36, True)]
    assert lines[1].translations == {"en": "First B"}


def test_repeated_verse_number_is_a_continuation(tmp_path):
    path = tmp_path / "chapter.csv"
    path.write_text("verse,ar\n1:1,a\n1:1,a again\n1:2,b\n", encoding="utf-8")
    lines, _ = read_lines(path, 1)
    assert [l.starts_verse for l in lines] == [True, False, True]


def test_write_lines_round_trip(tmp_path):
    path = tmp_path / "chapter.csv"
    path.write_text(CHAPTER_CSV, encoding="utf-8")
    lines, languages = read_lines(path, 55)
    write_lines(path, 55, lines, languages)
    assert read_lines(path, 55) == (lines, languages)
    assert "\r\r\n" not in path.read_bytes().decode()


@pytest.mark.parametrize("value, expected", [(5, (5, 5)), ("5-9", (5, 9)), ("5_9", (5, 9)),
                                             ([5, 9], (5, 9)), ("7", (7, 7))])
def test_parse_verses(value, expected):
    assert parse_verses(value) == expected


def make_recitation(tmp_path, name="Al-Mulk (67.1-3)", videos=None, chapter_csv=None):
    folder = tmp_path / "Reciter" / name
    folder.mkdir(parents=True)
    (folder / "audio.mp3").write_bytes(b"")
    (folder / "chapter.csv").write_text(
        chapter_csv or "verse,ar,en\n67:1,a,A\n,a2,A2\n67:2,b,B\n67:3,c,C\n", encoding="utf-8")
    (folder / "Markers.csv").write_text(
        "Name\tStart\tDuration\tTime Format\tType\n"
        + "".join(f"M\t0:{t:02d}.000\t0\tdecimal\tCue\n" for t in (1, 5, 9, 13, 20)),
        encoding="utf-8")
    if videos is not None:
        (folder / "videos.yaml").write_text(videos, encoding="utf-8")
    return Recitation(folder)


def test_recitation_from_folder_name(tmp_path):
    recitation = make_recitation(tmp_path)
    assert recitation.chapter.number == 67
    assert recitation.folder_verses == (1, 3)
    assert recitation.reciter == "Reciter"
    assert recitation.audio_path.name == "audio.mp3"
    # No videos.yaml: one video of everything.
    assert [(v.first_verse, v.last_verse) for v in recitation.videos] == [(1, 3)]


def test_folder_name_with_trailing_text(tmp_path):
    assert make_recitation(tmp_path, "As-Saffat (37.123-132)_").chapter.number == 37


def test_videos_yaml(tmp_path):
    recitation = make_recitation(tmp_path, videos=(
        "end_offset: -0.1\n"
        "videos:\n"
        "  - verses: 1-2\n"
        "    end_offset: -0.4\n"
        "  - 3\n"
        "  - verses: 2\n"
        "    background: video.mp4\n"
        "    name: with video\n"))
    first, second, third = recitation.videos
    assert (first.first_verse, first.last_verse, first.timing) == (1, 2, {"end_offset": -0.4})
    assert (second.first_verse, second.timing) == (3, {"end_offset": -0.1})
    assert third.background == recitation.folder / "video.mp4"
    assert first.resolved_timing(config.Timing()).end_offset == -0.4


def test_videos_yaml_typo_is_reported(tmp_path):
    recitation = make_recitation(tmp_path, videos="videos:\n  - verses: 1\n    end_ofset: -1\n")
    with pytest.raises(config.ConfigError, match="end_ofset"):
        recitation.videos


# -- timeline ---------------------------------------------------------------

def test_timeline_matches_v1_rules(tmp_path):
    recitation = make_recitation(tmp_path)
    timing = config.Timing(offset=-0.2, end_offset=-0.5)
    timeline = build_timeline(recitation.lines, recitation.boundaries,
                              VideoSpec(1, 2), timing)
    # Verse 1 spans two lines; verse 2 ends where verse 3 starts.
    assert [s.line.number for s in timeline.segments] == [1, 2, 3]
    assert timeline.audio_start == pytest.approx(0.8)
    assert timeline.audio_end == pytest.approx(12.5)
    assert [(s.start, s.end) for s in timeline.segments] == [
        (0.0, 4.0), (4.0, 8.0), (8.0, 11.7)]


def test_timeline_text_gap():
    from qtg.library import Line
    lines = [Line(1, 1, True, "a"), Line(2, 2, True, "b")]
    boundaries = [Boundary(0), Boundary(10, gap_start=8), Boundary(15)]
    timeline = build_timeline(lines, boundaries, VideoSpec(1, 2), config.Timing(offset=0))
    assert timeline.segments[0].text_end == 8
    assert timeline.segments[0].end == 10


def test_end_line_and_start_line(tmp_path):
    recitation = make_recitation(tmp_path)
    assert line_range(recitation.lines, VideoSpec(1, 3, end_line=2)) == (0, 1)
    assert line_range(recitation.lines, VideoSpec(1, 1, start_line=2)) == (1, 1)


def test_missing_verse_is_explained(tmp_path):
    recitation = make_recitation(tmp_path)
    with pytest.raises(TimelineError, match="available: 1-3"):
        line_range(recitation.lines, VideoSpec(5, 6))


def test_partial_markers(tmp_path):
    from qtg.library import Line
    lines = [Line(i, i, True, "x") for i in range(1, 6)]
    boundaries = [Boundary(t) for t in (0, 1, 2)]
    assert "no timing" in check_alignment(lines, boundaries)
    build_timeline(lines, boundaries, VideoSpec(1, 2), config.Timing(offset=0))
    with pytest.raises(TimelineError, match="no end"):
        build_timeline(lines, boundaries, VideoSpec(3, 3), config.Timing(offset=0))


def test_missing_end_marker_uses_audio_length():
    from qtg.library import Line
    lines = [Line(1, 1, True, "a"), Line(2, 2, True, "b")]
    timeline = build_timeline(lines, [Boundary(0), Boundary(5)], VideoSpec(1, 2),
                              config.Timing(offset=0), audio_duration=9.0)
    assert timeline.audio_end == 9.0


# -- background ---------------------------------------------------------------

def test_clip_pool_has_no_repeats_until_exhausted():
    pool = ClipPool([Path(str(i)) for i in range(5)], random.Random(1), allow_duplicates=False)
    first_round = {pool.next() for _ in range(5)}
    assert len(first_round) == 5
    assert pool.next() in first_round  # then it starts over instead of hanging


def test_plan_covers_every_line_exactly(tmp_path):
    from qtg.library import Line
    clips = tmp_path / "clips"
    clips.mkdir()
    for i in range(3):  # fewer clips than needed: v1 would loop forever here
        (clips / f"{i}.mp4").write_bytes(b"")
    lines = [Line(i, i, True, "x") for i in range(1, 6)]
    timeline = build_timeline(lines, [Boundary(t) for t in (0, 3, 9, 10, 16, 30)],
                              VideoSpec(1, 5), config.Timing(offset=0))
    settings = config.load()
    account = settings.account(None)
    account = account.__class__(**{**account.__dict__, "clips": (clips,)})
    plan = plan_random_clips(timeline, account, lambda p: ClipInfo(4.0, 1920, 1080, 30),
                             tmp_path, seed=3, cut_on_lines=True)
    assert len(plan.segments) == len(timeline.segments)
    for uses, segment in zip(plan.segments, timeline.segments):
        assert sum(u.duration for u in uses) == pytest.approx(segment.duration, abs=0.01)
        assert all(u.start + u.duration <= 4.0 for u in uses)
    # Same seed, same plan; and plans survive a JSON round trip.
    again = plan_random_clips(timeline, account, lambda p: ClipInfo(4.0, 1920, 1080, 30),
                              tmp_path, seed=3, cut_on_lines=True)
    assert again.to_json() == plan.to_json()
    assert Plan.from_json(plan.to_json()).to_json() == plan.to_json()


# -- numbering --------------------------------------------------------------

def test_number_lines_handles_splits_repeats_and_similar_starts():
    verses = {
        21: "لَوْ أَنزَلْنَا هَٰذَا ٱلْقُرْءَانَ عَلَىٰ جَبَلٍ لَّرَأَيْتَهُۥ خَٰشِعًا",
        22: "هُوَ ٱللَّهُ ٱلَّذِى لَآ إِلَٰهَ إِلَّا هُوَ عَٰلِمُ ٱلْغَيْبِ",
        23: "هُوَ ٱللَّهُ ٱلَّذِى لَآ إِلَٰهَ إِلَّا هُوَ ٱلْمَلِكُ ٱلْقُدُّوسُ",
    }
    lines = [
        "لَوْ أَنزَلْنَا هَذَا الْقُرْءَانَ عَلَى جَبَلٍ",
        "لَّرَأَيْتَهُ خَشِعًا",
        "لَّرَأَيْتَهُ خَشِعًا",  # repeated
        "هُوَ اللَّهُ",
        "الَّذِى لَا إِلَهَ إِلَّا هُوَ",
        "عَلِمُ الْغَيْبِ",
        "هُوَ اللَّهُ",  # same words, but verse 22 is finished: verse 23 starts
        "الَّذِى لَا إِلَهَ إِلَّا هُوَ",
        "الْمَلِكُ الْقُدُّوسُ",
    ]
    assert number_lines(lines, verses) == [21, None, None, 22, None, None, 23, None, None]


# -- settings ---------------------------------------------------------------

def test_settings_file_loads_and_accounts_inherit_defaults():
    settings = config.load()
    dutch = settings.account("dutch")
    assert dutch.language == "nl"
    assert dutch.translation_id == 235
    assert dutch.video.size == (576, 1024)
    assert dutch.text.arabic.font.name == "Hafs.ttf"
    with pytest.raises(config.ConfigError, match="Unknown account"):
        settings.account("nope")


def test_unknown_setting_is_reported(tmp_path):
    path = tmp_path / "settings.yaml"
    text = config.SETTINGS_FILE.read_text(encoding="utf-8")
    path.write_text(text.replace("clip_speed: 1.0", "clip_sped: 1.0"), encoding="utf-8")
    with pytest.raises(config.ConfigError, match="clip_sped"):
        config.load(path)


def test_continuous_footage_ignores_line_boundaries(tmp_path):
    from qtg.background import validate_plan
    from qtg.library import Line
    clips = tmp_path / "clips"
    clips.mkdir()
    for i in range(4):
        (clips / f"{i}.mp4").write_bytes(b"")
    lines = [Line(i, i, True, "x") for i in range(1, 4)]
    timeline = build_timeline(lines, [Boundary(t) for t in (0, 3, 9, 20)],
                              VideoSpec(1, 3), config.Timing(offset=0))
    account = config.load().account(None)
    account = account.__class__(**{**account.__dict__, "clips": (clips,)})
    plan = plan_random_clips(timeline, account, lambda p: ClipInfo(7.0, 1920, 1080, 30),
                             tmp_path, seed=5, cut_on_lines=False)
    assert len(plan.segments) == 1
    assert sum(u.duration for u in plan.segments[0]) == pytest.approx(20.0, abs=0.01)
    validate_plan(plan, timeline, single=False)


def test_single_background_video_start_and_length(tmp_path):
    from qtg.background import plan_single_video
    from qtg.library import Line
    video = tmp_path / "bg.mp4"
    video.write_bytes(b"")
    timeline = build_timeline([Line(1, 1, True, "a")], [Boundary(100), Boundary(130)],
                              VideoSpec(1, 1), config.Timing(offset=0))
    probe = lambda p: ClipInfo(60.0, 1920, 1080, 30)  # noqa: E731
    assert plan_single_video(timeline, video, probe, (576, 1024), tmp_path,
                             start=0).segments[0][0].start == 0
    with pytest.raises(ValueError, match="background_start"):
        plan_single_video(timeline, video, probe, (576, 1024), tmp_path)  # synced: 100s > 60s


@pytest.mark.parametrize("cut_on_lines", [True, False])
def test_clips_shorter_than_the_minimum_are_skipped(tmp_path, cut_on_lines):
    from qtg.library import Line
    clips = tmp_path / "clips"
    clips.mkdir()
    for name in ("short", "long1", "long2", "long3"):
        (clips / f"{name}.mp4").write_bytes(b"")
    lines = [Line(i, i, True, "x") for i in range(1, 4)]
    timeline = build_timeline(lines, [Boundary(t) for t in (0, 4, 9, 20)],
                              VideoSpec(1, 3), config.Timing(offset=0))
    import dataclasses
    account = config.load().account(None)  # with a fixed minimum, whatever settings.yaml says
    account = dataclasses.replace(account, clips=(clips,),
                                  video=dataclasses.replace(account.video, min_clip_duration=1.25))
    probe = lambda p: ClipInfo(0.8 if p.stem == "short" else 3.0, 1920, 1080, 30)  # noqa: E731
    for seed in range(20):
        plan = plan_random_clips(timeline, account, probe, tmp_path, seed=seed,
                                 cut_on_lines=cut_on_lines)
        uses = [u for segment in plan.segments for u in segment]
        assert not any("short" in u.clip for u in uses)
        assert all(u.duration >= account.video.min_clip_duration - 0.01 for u in uses)
