"""The GUI's 'Background clips' page: analyzing, choosing, previewing, saving."""

import subprocess
import threading
import time

import pytest

from qtg import config, harvest
from qtg.ffmpeg import ffmpeg
from qtg.gui.server import create_app
from tests.test_harvest import make_analysis


@pytest.fixture(scope="module")
def movie(tmp_path_factory):
    path = tmp_path_factory.mktemp("movies") / "Test Film.mp4"
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=320x180:rate=24:duration=12", "-pix_fmt", "yuv420p", str(path)],
                   check=True)
    return path


@pytest.fixture
def settings(tmp_path):
    settings = config.load()
    settings.root = tmp_path  # clip folders go to tmp_path/assets/background_clips
    settings.cache_dir = tmp_path / "cache"
    (tmp_path / "assets" / "background_clips" / "anime").mkdir(parents=True)
    return settings


@pytest.fixture
def app(settings):
    return create_app(settings)


def fake_analysis(movie, seconds=12, cuts=(6,)):
    analysis = make_analysis(seconds, cuts=cuts)
    analysis.movie = str(movie)
    analysis.width, analysis.height = 320, 180
    return analysis


def wait_for_job(client, seconds=30):
    deadline = time.time() + seconds
    while time.time() < deadline:
        job = client.get("/api/harvest/state").json["job"]
        if job and job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("the job did not finish")


def test_state_lists_clip_folders_and_defaults(app):
    state = app.test_client().get("/api/harvest/state").json
    assert [f["name"] for f in state["folders"]] == ["anime"]
    assert state["defaults"]["people_threshold"] == config.HarvestSettings().people_threshold
    assert state["job"] is None and state["recent"] == []


def test_analyzing_runs_in_the_background_then_gives_clips(app, movie, monkeypatch):
    calls = []

    def analyze(path, settings, cache_dir, progress=None, use_cache=True, people=True, log=None):
        calls.append(path)
        progress(50, 100)
        return fake_analysis(path)

    monkeypatch.setattr(harvest, "analyze", analyze)
    monkeypatch.setattr(harvest, "cached", lambda *a: None)
    client = app.test_client()
    started = client.post("/api/harvest/analyze", json={"movie": str(movie)}).json
    assert started["ready"] is False and started["job"]["kind"] == "analyze"
    job = wait_for_job(client)
    assert job["status"] == "done" and len(calls) == 1

    data = client.post("/api/harvest/candidates", json={"movie": str(movie)}).json
    assert data["shots"] == 2 and data["name"] == "Test Film"
    assert len(data["pieces"]) == 2
    first = data["pieces"][0]
    assert first["shot_start"] <= first["start"] < first["end"] <= first["shot_end"]
    # Analyzed once: asking again is instant.
    assert client.post("/api/harvest/analyze", json={"movie": str(movie)}).json["ready"] is True

    stricter = client.post("/api/harvest/candidates",
                           json={"movie": str(movie), "tuning": {"min_motion": 0.5}}).json
    assert stricter["pieces"] == [] and stricter["rejected"] == {"still": 2}


def test_one_job_at_a_time_and_cancelling(app, movie, monkeypatch):
    release = threading.Event()

    def analyze(path, settings, cache_dir, progress=None, use_cache=True, people=True, log=None):
        while not release.is_set():
            progress(1, 100)  # raises once cancelled
            time.sleep(0.01)
        return fake_analysis(path)

    monkeypatch.setattr(harvest, "analyze", analyze)
    monkeypatch.setattr(harvest, "cached", lambda *a: None)
    client = app.test_client()
    client.post("/api/harvest/analyze", json={"movie": str(movie)})
    busy = client.post("/api/harvest/analyze", json={"movie": str(movie), "reanalyze": True})
    assert busy.status_code == 400 and "busy" in busy.json["error"]
    client.post("/api/harvest/cancel", json={})
    assert wait_for_job(client)["status"] == "cancelled"
    release.set()


def test_preview_and_saving_clips(app, settings, movie):
    manager = app.config["harvester"]
    manager.analyses[str(movie.resolve())] = fake_analysis(movie.resolve())
    client = app.test_client()

    preview = client.get(f"/media/harvest/preview?movie={movie}&start=1&end=3")
    assert preview.status_code == 200 and preview.mimetype == "video/mp4" and len(preview.data) > 1000

    clips = [{"start": 1.0, "end": 3.5, "regions": "LCR"}, {"start": 7.0, "end": 9.0, "regions": "R"}]
    job = client.post("/api/harvest/export", json={"movie": str(movie), "folder": "new folder",
                                                   "name": "Test Film", "clips": clips}).json
    assert job["kind"] == "export"
    job = wait_for_job(client)
    assert job["status"] == "done", job["error"]
    assert job["result"] == {"folder": "new folder", "count": 2,
                             "files": ["Test Film (1).mp4", "Test Film (2).mp4"]}
    folder = settings.root / "assets" / "background_clips" / "new folder"
    probe = harvest.probe(folder / "Test Film (2).mp4")
    assert (probe.width, probe.height) == (180, 180)  # cropped to the right square
    assert harvest.probe(folder / "Test Film (1).mp4").duration == pytest.approx(2.5, abs=0.1)

    data = client.post("/api/harvest/candidates", json={"movie": str(movie)}).json
    assert data["harvested_in"] == ["new folder"]


@pytest.mark.parametrize("change, message", [
    ({"folder": "../outside"}, "clip folder"),
    ({"folder": "_review"}, "clip folder"),
    ({"name": "a/b"}, "file name"),
    ({"clips": [{"start": 1, "end": 2, "regions": "LR"}]}, "Unknown crop"),
    ({"clips": [{"start": 5, "end": 99}]}, "outside the movie"),
    ({"clips": []}, "No clips"),
])
def test_saving_refuses_bad_input(app, movie, change, message):
    app.config["harvester"].analyses[str(movie.resolve())] = fake_analysis(movie.resolve())
    request = {"movie": str(movie), "folder": "anime", "name": "Film",
               "clips": [{"start": 1, "end": 2}], **change}
    response = app.test_client().post("/api/harvest/export", json=request)
    assert response.status_code == 400 and message in response.json["error"]


def test_unknown_or_unanalyzed_movies_are_refused(app, movie):
    client = app.test_client()
    missing = client.post("/api/harvest/candidates", json={"movie": "C:/nope/film.mp4"})
    assert missing.status_code == 400 and "not found" in missing.json["error"]
    fresh = client.get(f"/media/harvest/preview?movie={movie}&start=0&end=1")
    assert fresh.status_code == 400 and "analyzed" in fresh.json["error"]


def test_saving_with_a_free_crop(app, settings, movie):
    app.config["harvester"].analyses[str(movie.resolve())] = fake_analysis(movie.resolve())
    client = app.test_client()
    assert client.get("/api/harvest/state").json["aspect"] == pytest.approx(576 / 1024)
    clips = [{"start": 1, "end": 2, "crop": [0.2, 0.3]}, {"start": 3, "end": 4, "crop": [0, 1]}]
    client.post("/api/harvest/export", json={"movie": str(movie), "folder": "anime", "name": "Free",
                                             "clips": clips})
    assert wait_for_job(client)["status"] == "done"
    folder = settings.root / "assets" / "background_clips" / "anime"
    narrow = harvest.probe(folder / "Free (1).mp4")
    assert (narrow.width, narrow.height) == (102, 180)  # narrowest for 9:16 (101.25 -> even)
    assert harvest.probe(folder / "Free (2).mp4").width == 320
    bad = client.post("/api/harvest/export", json={"movie": str(movie), "folder": "anime",
                                                   "clips": [{"start": 1, "end": 2, "crop": "left"}]})
    assert bad.status_code == 400 and "crop" in bad.json["error"]


def test_big_previews_and_motion_per_part(app, movie):
    analysis = fake_analysis(movie.resolve())
    analysis.regions = analysis.motion[:, None].repeat(3, axis=1) * [1, 1, 2]
    app.config["harvester"].analyses[str(movie.resolve())] = analysis
    client = app.test_client()
    big = client.get(f"/media/harvest/preview?movie={movie}&start=1&end=2&height=720")
    assert big.status_code == 200
    assert harvest.probe(app.config["harvester"].preview(str(movie), 1, 2, 720)).height == 720
    assert client.get(f"/media/harvest/preview?movie={movie}&start=1&end=2&height=999").status_code == 400
    piece = client.post("/api/harvest/candidates", json={"movie": str(movie)}).json["pieces"][0]
    assert piece["region_motion"] == pytest.approx([0.05, 0.05, 0.1])


def test_clips_are_always_saved_at_normal_speed(app, settings, movie):
    """Speed in the app is only for watching the previews faster."""
    app.config["harvester"].analyses[str(movie.resolve())] = fake_analysis(movie.resolve())
    client = app.test_client()
    client.post("/api/harvest/export", json={"movie": str(movie), "folder": "anime", "name": "Normal",
                                             "clips": [{"start": 1, "end": 5, "speed": 2}]})
    assert wait_for_job(client)["status"] == "done"
    saved = harvest.probe(settings.root / "assets" / "background_clips" / "anime" / "Normal (1).mp4")
    assert saved.duration == pytest.approx(4, abs=0.1) and saved.fps == pytest.approx(24)
