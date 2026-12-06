import subprocess
from pathlib import Path

import imageio_ffmpeg
import pytest

from qtg import cli, config, mp4meta, randomizer
from tests.test_random import make_library


def make_mp4(path: Path, seconds: float) -> Path:
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"color=black:s=64x64:d={seconds}",
                    "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono",
                    "-t", str(seconds), "-c:v", "libx264", "-c:a", "aac", str(path)], check=True)
    return path


@pytest.fixture(scope="module")
def videos(tmp_path_factory):
    folder = tmp_path_factory.mktemp("videos")
    return {"long": make_mp4(folder / "long.mp4", 65), "short": make_mp4(folder / "short.mp4", 20)}


def test_header_duration_is_changed_but_streams_are_not(videos, tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(videos["long"].read_bytes())
    before = video.read_bytes()
    assert mp4meta.read_header(video).seconds == pytest.approx(65, abs=0.1)
    old, new = mp4meta.set_duration(video, 59)
    assert (round(old), new) == (65, 59)
    assert mp4meta.read_header(video).seconds == 59
    assert mp4meta.stream_seconds(video) == pytest.approx(65, abs=0.1)
    changed = [i for i, (a, b) in enumerate(zip(before, video.read_bytes())) if a != b]
    assert len(changed) <= 4 and len(before) == video.stat().st_size  # only the duration bytes


@pytest.mark.parametrize("which, shortened", [("long", True), ("short", False)])
def test_only_videos_of_a_minute_or_longer_are_shortened(videos, tmp_path, which, shortened):
    video = tmp_path / "v.mp4"
    video.write_bytes(videos[which].read_bytes())
    account = config.load().account(None)
    assert cli.shorten_metadata(account, video) == shortened
    expected = 59 if shortened else mp4meta.stream_seconds(video)
    assert mp4meta.read_header(video).seconds == pytest.approx(expected, abs=0.1)


def test_shorten_and_restore_commands(videos, tmp_path):
    settings = config.load()
    video = tmp_path / "v.mp4"
    video.write_bytes(videos["short"].read_bytes())
    assert cli.cmd_shorten(settings, cli.parser().parse_args(["shorten", str(video), "--seconds", "10"])) == 0
    assert mp4meta.read_header(video).seconds == 10
    assert cli.cmd_shorten(settings, cli.parser().parse_args(["shorten", str(video), "--restore"])) == 0
    assert mp4meta.read_header(video).seconds == pytest.approx(20, abs=0.1)


def test_count_command(tmp_path):
    settings = config.load()
    settings.recitations_dir = make_library(tmp_path / "surahs", {
        "Al-Fatihah (1.1-3)": "videos:\n  - verses: 1-2\n  - verses: 3\n"})
    settings.history_file = tmp_path / "history.json"

    def run(*argv):
        assert cli.cmd_count(settings, cli.parser().parse_args(["count", *argv])) == 0
        return randomizer.History(settings.history_file)

    key = "Reciter/Al-Fatihah (1.1-3) | 1-2"
    account = settings.account(None).name
    assert run("fatihah", "1-2", "--set", "5").count(account, key) == 5
    assert run("fatihah", "1-2", "--add", "-2").count(account, key) == 3
    assert run("fatihah", "1-2", "--add", "-9").count(account, key) == 0
    assert run("fatihah", "3", "--set", "2", "--account", "dutch").count("dutch", "Reciter/Al-Fatihah (1.1-3) | 3") == 2
    assert run("--reset-all", "--account", "dutch").data.get("dutch") is None
