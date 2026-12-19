"""The GUI's back end: data, editors, safety checks (no window, no rendering)."""

import pytest

from qtg import config, randomizer
from qtg.gui import service
from qtg.gui.server import create_app
from tests.test_random import make_library


@pytest.fixture
def settings(tmp_path):
    settings = config.load()
    settings.recitations_dir = make_library(tmp_path / "surahs", {
        "Al-Fatihah (1.1-3)": "videos:\n  - verses: 1-2\n    end_offset: -0.4\n  - verses: 3\n"})
    settings.history_file = tmp_path / "history.json"
    settings.cache_dir = tmp_path / "cache"
    settings.output_dir = tmp_path / "output"
    return settings


@pytest.fixture
def client(settings):
    return create_app(settings).test_client()


RID = "Reciter/Al-Fatihah (1.1-3)"


def test_library_and_detail(client):
    library = client.get("/api/library").json
    assert [r["id"] for r in library] == [RID]
    assert [v["label"] for v in library[0]["videos"]] == ["1-2", "3"]
    detail = client.get(f"/api/recitation?r={RID}").json
    assert [r["ar"] for r in detail["rows"]] == ["a", "b", "c"]
    assert len(detail["markers"]) == 4 and detail["alignment"] is None
    assert detail["videos_file"]["videos"][0] == {"verses": "1-2", "end_offset": -0.4}


def test_saving_lines_round_trips_and_rejects_bad_verses(client, settings):
    rows = [{"verse": "1:1", "ar": "a", "translations": {"en": "A"}},
            {"verse": "", "ar": "a2", "translations": {"en": "A2"}},
            {"verse": "1:2", "ar": "b", "translations": {"en": "B"}}]
    detail = client.post("/api/recitation/lines", json={"r": RID, "languages": ["en"], "rows": rows}).json
    assert [r["ar"] for r in detail["rows"]] == ["a", "a2", "b"] and detail["languages"] == ["en"]
    path = settings.recitations_dir / RID / "chapter.csv"
    before = path.read_text(encoding="utf-8")
    bad = [{"verse": "2:9", "ar": "x", "translations": {}}]  # wrong chapter
    response = client.post("/api/recitation/lines", json={"r": RID, "languages": ["en"], "rows": bad})
    assert response.status_code == 400 and "Not saved" in response.json["error"]
    assert path.read_text(encoding="utf-8") == before  # the old file is back


def test_saving_videos_and_rejecting_typos(client, settings):
    videos = [{"verses": "1-2", "end_offset": "-0.3", "name": "", "cut_on_lines": False},
              {"verses": "3", "background": "video.mp4", "background_start": "0"}]
    detail = client.post("/api/recitation/videos", json={"r": RID, "top": {"end_offset": ""},
                                                          "videos": videos}).json
    assert detail["videos_file"]["videos"] == [
        {"verses": "1-2", "end_offset": -0.3, "cut_on_lines": False},
        {"verses": "3", "background": "video.mp4", "background_start": 0}]
    path = settings.recitations_dir / RID / "videos.yaml"
    before = path.read_text(encoding="utf-8")
    response = client.post("/api/recitation/videos", json={"r": RID, "top": {}, "videos": [{"verses": "x-y"}]})
    assert response.status_code == 400
    assert path.read_text(encoding="utf-8") == before


def test_paths_outside_the_project_are_refused(client):
    assert client.get("/media/video?path=../../settings.yaml").status_code == 400
    assert client.get("/api/recitation?r=../../..").status_code == 400
    assert client.get("/fonts/../settings.yaml").status_code == 404


def test_resolve_make_random_and_by_video(settings):
    recitation, spec, key = service.resolve_make(settings, {"rid": RID, "video": 1})
    assert (spec.first_verse, key) == (3, None)
    recitation, spec, key = service.resolve_make(settings, {"rid": RID, "verses": "2-3"})
    assert (spec.first_verse, spec.last_verse) == (2, 3)  # not listed: made ad hoc
    _, spec, key = service.resolve_make(settings, {"random": True})
    assert key and key.startswith(RID)
    _, _, key = service.resolve_make(settings, {"random": True, "no_track": True})
    assert key is None  # untracked picks are never counted


def test_counts_and_undo_via_api(client, settings):
    key = f"{RID} | 1-2"
    assert client.post("/api/count", json={"key": key, "delta": 1}).json["count"] == 1
    stats = client.get("/api/stats").json
    assert stats["made"] == 1 and stats["never"] == 1
    assert client.post("/api/count/undo", json={}).json["undone"]["key"] == key
    assert randomizer.History(settings.history_file).count(settings.account(None).name, key) == 0


def test_videos_list_and_delete(client, settings):
    folder = settings.output_dir / "quran_2_listen"
    folder.mkdir(parents=True)
    video = folder / "Al-Fatihah (1.1-2) - Reciter - quran_2_listen en 2026-11-23 10.00.00.mp4"
    video.write_bytes(b"x")
    video.with_suffix(".plan.json").write_text("{}")
    listed = client.get("/api/videos").json
    assert listed[0]["caption"] == "Al-Fatihah (1:1-2) - Reciter"
    assert client.post("/api/videos/delete", json={"path": listed[0]["path"]}).status_code == 200
    assert not video.exists() and not video.with_suffix(".plan.json").exists()


def test_a_job_that_is_not_ready_stops_with_next_steps(settings, monkeypatch):
    from qtg import pipeline

    class FakeQuran:
        def arabic(self, chapter): return ["a", "b", "c", "d", "e", "f", "g"]
        def translation(self, chapter, tid): return ["A"] * 7

    monkeypatch.setattr(pipeline, "quran_client", lambda s: FakeQuran())
    folder = settings.recitations_dir / "Reciter" / "Al-Fatihah (1.4-7)"
    folder.mkdir()
    (folder / "audio.mp3").write_bytes(b"")
    runner = service.JobRunner(settings)
    job = runner.submit({"rid": "Reciter/Al-Fatihah (1.4-7)", "video": 0})
    import time
    for _ in range(100):
        if job.status not in ("queued", "running"):
            break
        time.sleep(0.05)
    assert job.status == "stopped" and "Next steps" in job.error
    assert (folder / "chapter.csv").is_file()


def test_preferences_are_saved_in_a_file_and_given_to_the_page(settings, tmp_path):
    settings.root = tmp_path  # keep the real gui_prefs.json out of the test
    client = create_app(settings).test_client()
    assert client.get("/prefs.js").data.decode() == "window.QTG_PREFS = {};"
    client.post("/api/prefs", json={"account": "dutch", "theme": "lapis", "volume": 0.25})
    client.post("/api/prefs", json={"theme": "parchment"})  # merged, not replaced
    restarted = create_app(settings).test_client()  # like opening the app again
    script = restarted.get("/prefs.js").data.decode()
    assert '"account": "dutch"' in script and '"theme": "parchment"' in script and '"volume": 0.25' in script
    assert restarted.post("/api/prefs", json=["not", "an", "object"]).status_code == 400


def _plan_file(path, segments, made=None):
    import json
    use = {"clip": "assets/background_clips/anime/a.mp4", "start": 0, "duration": 2,
           "x": 0.5, "y": 0.5, "mirror": False, "still": False}
    data = {"seed": 1, "speed": 1.0, "segments": [[dict(use)] for _ in range(segments)]}
    if made:
        data["made"] = made
    path.write_text(json.dumps(data), encoding="utf-8")


def test_how_a_video_was_made_saved_or_worked_out(settings):
    folder = settings.output_dir / "dutch"
    folder.mkdir(parents=True)
    # an older video: nothing saved, worked out from the name and its footage plan
    old = folder / "Al-Fatihah (1.1-2) - Reciter - dutch nl 2026-11-20 10.00.00.mp4"
    old.write_bytes(b"x")
    _plan_file(old.with_suffix(".plan.json"), segments=1)  # one piece of footage, 3 lines: continuous
    info = service.made_video_info(settings, "dutch/" + old.name)
    assert info["source"] == "guessed" and info["rid"] == RID and info["video_index"] == 0
    assert info["made"]["account"] == "dutch" and info["made"]["continuous"] is True
    # a newer video: read back exactly as saved
    new = folder / "Al-Fatihah (1.3) - Reciter - dutch nl 2026-11-23 10.00.00.mp4"
    new.write_bytes(b"x")
    made = {"recitation": RID, "first": 3, "last": 3, "name": None, "account": "dutch",
            "continuous": False, "preview": True, "keep_duration": True}
    _plan_file(new.with_suffix(".plan.json"), segments=1, made=made)
    info = service.made_video_info(settings, "dutch/" + new.name)
    assert info["source"] == "saved" and info["made"] == made and info["video_index"] == 1


def test_a_reviewed_video_can_be_set_to_never_pick(client, settings):
    folder = settings.output_dir / "dutch"
    folder.mkdir(parents=True)
    video = folder / "Al-Fatihah (1.1-2) - Reciter - dutch nl 2026-11-20 10.00.00.mp4"
    video.write_bytes(b"x")
    made = {"recitation": RID, "first": 1, "last": 2, "name": None, "account": "dutch",
            "continuous": False, "preview": False, "keep_duration": False}
    _plan_file(video.with_suffix(".plan.json"), segments=1, made=made)
    path = "dutch/" + video.name

    info = client.get(f"/api/videos/info?path={path}").json
    assert info["random_key"] and info["never"] is False
    client.post("/api/never", json={"key": info["random_key"], "never": True})
    assert client.get(f"/api/videos/info?path={path}").json["never"] is True
    # the same video in the Make page's list and on the Random history page
    assert client.get("/api/library").json[0]["videos"][0]["never"] is True
    stats = client.get("/api/stats?account=dutch").json
    assert next(i for i in stats["items"] if i["key"] == info["random_key"])["never"] is True

    client.post("/api/never", json={"key": info["random_key"], "never": False})
    assert client.get(f"/api/videos/info?path={path}").json["never"] is False


def test_a_video_random_picks_cant_choose_has_no_never_pick(client, settings):
    folder = settings.output_dir / "dutch"
    folder.mkdir(parents=True)
    video = folder / "Al-Fatihah (1.2-3) - Reciter - dutch nl 2026-11-20 10.00.00.mp4"  # not in videos.yaml
    video.write_bytes(b"x")
    made = {"recitation": RID, "first": 2, "last": 3, "name": None, "account": "dutch",
            "continuous": False, "preview": False, "keep_duration": False}
    _plan_file(video.with_suffix(".plan.json"), segments=1, made=made)
    info = client.get(f"/api/videos/info?path=dutch/{video.name}").json
    assert info["random_key"] is None and info["never"] is False


def test_own_background_video_cut_is_recognised(settings):
    import json
    rec = settings.recitations_dir / RID
    (rec / "videos.yaml").write_text("videos:\n  - verses: 1-2\n  - verses: 1-2\n    background: video.mp4\n"
                                     "    name: with video\n", encoding="utf-8")
    folder = settings.output_dir / "quran_2_listen"
    folder.mkdir(parents=True)
    video = folder / "Al-Fatihah (1.1-2) - Reciter - quran_2_listen en 2026-11-20 10.00.00.mp4"
    video.write_bytes(b"x")
    clip = (rec / "video.mp4").relative_to(settings.root) if settings.root in rec.parents else rec / "video.mp4"
    video.with_suffix(".plan.json").write_text(json.dumps({"seed": None, "speed": 1, "segments": [[{
        "clip": str(clip), "start": 0, "duration": 5}]]}), encoding="utf-8")
    info = service.made_video_info(settings, "quran_2_listen/" + video.name)
    assert info["made"]["name"] == "with video" and info["made"]["continuous"] is False


def test_remaking_with_footage_whose_lines_changed_explains_why(settings, monkeypatch):
    folder = settings.output_dir / "quran_2_listen"
    folder.mkdir(parents=True)
    video = folder / "Al-Fatihah (1.1-2) - Reciter - quran_2_listen en 2026-11-20 10.00.00.mp4"
    video.write_bytes(b"x")
    _plan_file(video.with_suffix(".plan.json"), segments=5)  # the video now has 2 lines, not 5
    runner = service.JobRunner(settings)
    job = runner.submit({"rid": RID, "first": 1, "last": 2, "plan": "quran_2_listen/" + video.name})
    assert job.title.endswith("same footage")
    import time
    for _ in range(100):
        if job.status not in ("queued", "running"):
            break
        time.sleep(0.05)
    assert job.status == "failed" and "lines of this recitation changed" in job.error


def test_plans_keep_how_they_were_made(tmp_path):
    from qtg.background import ClipUse, Plan
    plan = Plan(seed=3, speed=1.0, segments=[[ClipUse("a.mp4", 0, 2)]], made={"first": 1})
    plan.save(tmp_path / "p.json")
    assert Plan.load(tmp_path / "p.json").made == {"first": 1}
    plan.made = None
    assert "made" not in plan.to_json()  # older readers see the same file as before


def test_cancelling_a_waiting_video_and_a_running_one(settings, monkeypatch):
    import threading
    from pathlib import Path
    import time

    from qtg import render

    started = threading.Event()

    def slow_render(job, probe):  # stands in for MoviePy: writes, then reports frames
        Path(job.output).write_bytes(b"half a video")
        Path(job.output).with_name(Path(job.output).stem + ".temp-audio.m4a").write_bytes(b"a")
        started.set()
        for _ in job.logger.iter_bar(t=range(400)):  # how MoviePy reports video frames
            time.sleep(0.01)

    monkeypatch.setattr(render, "render", slow_render)
    from qtg import pipeline

    real_prepare = pipeline.prepare

    def fake_prepare(settings_, recitation, spec, account, **kwargs):
        from qtg.background import ClipUse, Plan
        from qtg.timeline import build_timeline
        timeline = build_timeline(recitation.lines, recitation.boundaries, spec, account.timing)
        plan = Plan(1, 1.0, [[ClipUse("a.mp4", 0, s.duration)] for s in timeline.segments])
        output = settings_.output_dir / account.name / "test video.mp4"
        return pipeline.Prepared(recitation, spec, account, timeline, plan, output)

    monkeypatch.setattr(pipeline, "prepare", fake_prepare)
    (settings.recitations_dir / RID / "audio.mp3").write_bytes(b"")
    runner = service.JobRunner(settings)
    first = runner.submit({"rid": RID, "video": 0})
    second = runner.submit({"rid": RID, "video": 1})
    assert started.wait(10), (first.status, first.error, first.log[-2:])
    runner.cancel(second.id)
    assert second.status == "cancelled"  # never started
    runner.cancel(first.id)
    for _ in range(200):
        if first.status not in ("queued", "running"):
            break
        time.sleep(0.02)
    assert first.status == "cancelled" and first.video is None, (first.error, first.log[-1:])
    folder = settings.output_dir / settings.account(None).name
    assert not any(folder.iterdir())  # half-written video, plan and temp audio are gone
    assert pipeline.prepare is fake_prepare and real_prepare is not None


def test_window_follows_video_fullscreen():
    from qtg.gui.app import WindowApi

    class FakeWindow:
        toggles = 0

        def toggle_fullscreen(self):
            self.toggles += 1

    api, window = WindowApi(), FakeWindow()
    api.attach(window)
    assert api.set_fullscreen(True) is True and window.toggles == 1
    assert api.set_fullscreen(True) is True and window.toggles == 1  # no double toggle
    assert api.set_fullscreen(False) is False and window.toggles == 2
    assert [n for n in vars(api) if not n.startswith("_")] == []  # nothing else exposed to the page
