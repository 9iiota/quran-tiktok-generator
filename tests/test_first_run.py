from pathlib import Path

import pytest

from qtg import cli, config, pipeline, randomizer
from qtg.library import Library, Recitation, VideoSpec

MARKERS_HEADER = "Name\tStart\tDuration\tTime Format\tType\n"


class FakeQuran:
    def arabic(self, chapter):
        return [f"arabic {v}" for v in range(1, 8)]

    def translation(self, chapter, translation_id):
        return [f"translation {translation_id} {v}" for v in range(1, 8)]


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "quran_client", lambda s: FakeQuran())
    settings = config.load()
    settings.recitations_dir = tmp_path / "surahs"
    settings.history_file = tmp_path / "history.json"
    settings.cache_dir = tmp_path / "cache"
    folder = settings.recitations_dir / "Reciter" / "Al-Fatihah (1.1-3)"
    folder.mkdir(parents=True)
    (folder / "audio.mp3").write_bytes(b"")  # a new folder: just the audio
    return settings


def folder_of(settings) -> Path:
    return settings.recitations_dir / "Reciter" / "Al-Fatihah (1.1-3)"


def write_markers(folder: Path, times):
    (folder / "Markers.csv").write_text(
        MARKERS_HEADER + "".join(f"M\t0:{t:02d}.000\t0\tdecimal\tCue\n" for t in times),
        encoding="utf-8")


def test_first_make_creates_chapter_csv_and_explains_next_steps(settings, capsys):
    args = cli.parser().parse_args(["make", "fatihah", "--no-input"])
    assert cli.cmd_make(settings, args) == 0  # not an error
    folder = folder_of(settings)
    text = (folder / "chapter.csv").read_text(encoding="utf-8")
    assert text.splitlines()[0] == "verse,ar,en,nl"
    assert "1:3,arabic 3,translation 20 3,translation 235 3" in text
    assert (folder / "videos.yaml").is_file()
    out = capsys.readouterr().out
    assert "Next steps" in out and "Markers.csv" in out


def test_second_make_goes_ahead_once_markers_exist(settings):
    cli.cmd_make(settings, cli.parser().parse_args(["make", "fatihah", "--no-input"]))
    write_markers(folder_of(settings), (0, 4, 8, 12))  # 3 lines + end
    recitation = Recitation(folder_of(settings))
    ready, messages = pipeline.ensure_ready(settings, recitation)
    assert ready and messages == []


def test_more_markers_than_lines_stops_with_an_explanation(settings):
    cli.cmd_make(settings, cli.parser().parse_args(["make", "fatihah", "--no-input"]))
    write_markers(folder_of(settings), (0, 2, 4, 6, 8, 10, 12))  # split markers, text not split
    recitation = Recitation(folder_of(settings))
    with pytest.raises(ValueError, match="Split the text in chapter.csv"):
        pipeline.prepare(settings, recitation, VideoSpec(1, 3), settings.account(None))


def test_random_skips_unfinished_recitations(settings):
    library = Library(settings.recitations_dir)
    assert randomizer.candidates(library.recitations(), settings.recitations_dir) == []
    cli.cmd_make(settings, cli.parser().parse_args(["make", "fatihah", "--no-input"]))
    assert randomizer.candidates(library.recitations(), settings.recitations_dir) == []  # no markers
    write_markers(folder_of(settings), (0, 4, 8, 12))
    assert len(randomizer.candidates(library.recitations(), settings.recitations_dir)) == 1


@pytest.mark.parametrize("markers", [(0, 4, 8, 12), (0, 4, 8)], ids=["end marker", "no end marker"])
def test_missing_audio_is_something_to_add_not_an_error(settings, capsys, markers):
    # A fresh clone has the text and markers of every recitation but no audio.
    cli.cmd_make(settings, cli.parser().parse_args(["make", "fatihah", "--no-input"]))
    folder = folder_of(settings)
    write_markers(folder, markers)
    (folder / "audio.mp3").unlink()

    report = pipeline.check(settings, Recitation(folder))
    assert report.errors == []
    assert report.ok
    assert any("No audio file" in item for item in report.missing)

    args = cli.parser().parse_args(["check", "fatihah"])
    assert cli.cmd_check(settings, args) == 0
    out = capsys.readouterr().out
    assert "0 with errors, 1 still need audio or footage" in out
    assert "to add: No audio file" in out
