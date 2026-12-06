import difflib
from pathlib import Path
import shutil

import pytest

from qtg import config
from qtg import settings_editor as se


@pytest.fixture
def copy(tmp_path):
    """A copy of settings.yaml with every editable setting at its default, so the
    tests don't depend on what you changed in your own settings."""
    path = tmp_path / "settings.yaml"
    shutil.copy(config.SETTINGS_FILE, path)
    settings = config.load(path)
    se.save(se.reset_changes(settings, None, path), settings, path)
    path.with_name("settings.yaml.bak").unlink(missing_ok=True)
    return path


def changed_lines(before: str, after: str) -> list[str]:
    return [l for l in difflib.ndiff(before.splitlines(), after.splitlines()) if l[:2] in ("- ", "+ ")]


def test_only_the_settings_line_changes_and_its_comment_stays(copy):
    before = copy.read_text(encoding="utf-8")
    settings = config.load(copy)
    done = se.save({"min_clip_duration": "1.5"}, settings, copy)
    assert done == [("defaults.video.min_clip_duration", 1.25, 1.5)]
    after = copy.read_text(encoding="utf-8")
    diff = changed_lines(before, after)
    assert len(diff) == 2  # one line out, one line in
    old, new = diff[0][2:], diff[1][2:]
    assert old.index("#") == new.index("#")  # comment still in the same column
    assert config.load(copy).account(None).video.min_clip_duration == 1.5
    assert copy.with_name("settings.yaml.bak").read_text(encoding="utf-8") == before


def test_types_off_values_and_quoting(copy):
    settings = config.load(copy)
    se.save({"fps": "30", "metadata_duration": "off", "cut_on_lines": "no",
             "caption": "{surah} {chapter}:{verses} #quran", "harvest.crf": "20"}, settings, copy)
    loaded = config.load(copy)
    video = loaded.account(None).video
    assert (video.fps, video.metadata_duration, video.cut_on_lines) == (30, None, False)
    assert loaded.upload.caption == "{surah} {chapter}:{verses} #quran"  # '#' is not a comment
    assert loaded.harvest.crf == 20


@pytest.mark.parametrize("key, value, message", [
    ("min_clip_duration", "abc", "not a number"),
    ("min_clip_duration", "0", "at least"),
    ("harvest.crf", "20.5", "whole number"),
    ("encoder_preset", "turbo", "choose one of"),
    ("default_account", "nobody", "choose one of"),
    ("nonsense", "1", "Unknown setting"),
    ("offset", "1", None),  # fine
])
def test_bad_values_are_refused_and_nothing_is_written(copy, key, value, message):
    before = copy.read_text(encoding="utf-8")
    settings = config.load(copy)
    if message is None:
        se.save({key: value}, settings, copy)
        return
    with pytest.raises(config.ConfigError, match=message):
        se.save({key: value}, settings, copy)
    assert copy.read_text(encoding="utf-8") == before


def test_missing_settings_and_sections_are_added(copy):
    text = copy.read_text(encoding="utf-8")
    text = text.replace("random:\n  repeat_chance: 25\n", "")
    text = text.replace("    clip_speed: 1.0              # playback speed of the background footage\n", "")
    copy.write_text(text, encoding="utf-8")
    settings = config.load(copy)
    se.save({"repeat_chance": "6", "clip_speed": "1.25"}, settings, copy)
    loaded = config.load(copy)
    assert loaded.random_repeat_chance == 6 and loaded.account(None).video.clip_speed == 1.25


def test_accounts_that_override_a_default_are_reported(copy):
    text = copy.read_text(encoding="utf-8").replace(
        "  dutch:\n    language: nl\n", "  dutch:\n    language: nl\n    video:\n      min_clip_duration: 2\n")
    copy.write_text(text, encoding="utf-8")
    item = next(i for s in se.current_values(config.load(copy), copy) for i in s["settings"]
                if i["key"] == "defaults.video.min_clip_duration")
    assert item["overridden_by"] == ["dutch"]


def test_gui_saves_and_uses_the_new_settings_right_away(copy):
    from qtg.gui.server import create_app

    settings = config.load(copy)
    client = create_app(settings).test_client()
    sections = client.get("/api/settings").json
    assert any(i["key"] == "defaults.video.min_clip_duration" for s in sections for i in s["settings"])
    result = client.post("/api/settings", json={"changes": {"defaults.video.min_clip_duration": 2}}).json
    assert result["changed"] == [{"key": "defaults.video.min_clip_duration", "old": 1.25, "new": 2}]
    assert settings.account(None).video.min_clip_duration == 2  # the running app sees it
    bad = client.post("/api/settings", json={"changes": {"defaults.video.min_clip_duration": -1}})
    assert bad.status_code == 400


def test_reset_to_default(copy):
    settings = config.load(copy)
    se.save({"min_clip_duration": 2, "fps": 30, "cut_on_lines": False}, settings, copy)
    settings = config.load(copy)
    items = {i["key"]: i for s in se.current_values(settings, copy) for i in s["settings"]}
    assert items["defaults.video.min_clip_duration"]["is_default"] is False
    assert items["defaults.video.min_clip_duration"]["default"] == 1.25
    assert items["default_account"]["has_default"] is False  # nothing to reset to
    # one setting
    assert se.reset_changes(settings, ["min_clip_duration"], copy) == {"defaults.video.min_clip_duration": 1.25}
    # everything that isn't at its default
    changes = se.reset_changes(settings, None, copy)
    assert changes == {"defaults.video.min_clip_duration": 1.25, "defaults.video.fps": None,
                       "defaults.video.cut_on_lines": True}
    se.save(changes, settings, copy)
    video = config.load(copy).account(None).video
    assert (video.min_clip_duration, video.fps, video.cut_on_lines) == (1.25, None, True)
    assert se.reset_changes(config.load(copy), None, copy) == {}
    with pytest.raises(config.ConfigError, match="no default"):
        se.reset_changes(settings, ["default_account"], copy)


def test_cli_reset(copy, monkeypatch, capsys):
    from qtg import cli

    settings = config.load(copy)
    se.save({"min_clip_duration": 2, "fps": 30}, settings, copy)
    run = lambda *a: cli.cmd_settings(config.load(copy), cli.parser().parse_args(["--settings", str(copy), "settings", *a]))  # noqa: E731
    assert run("min_clip_duration", "--reset") == 0
    assert config.load(copy).account(None).video.min_clip_duration == 1.25
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    run("--reset")  # asks, answer no: nothing changes
    assert config.load(copy).account(None).video.fps == 30
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    run("--reset")
    assert config.load(copy).account(None).video.fps is None


def test_usable_clip_counts(tmp_path, monkeypatch):
    import dataclasses
    from qtg import background, clip_lengths

    settings = config.load()
    folders = {}
    for name, lengths in (("anime", [0.8, 1.3, 2.0, 5.0]), ("Real", [3.0, 10.0])):
        folder = tmp_path / name
        folder.mkdir()
        for i, length in enumerate(lengths):
            (folder / f"{i}.mp4").write_bytes(b"x" * (i + 1))
        folders[folder] = lengths
    lengths_by_file = {f.resolve(): l for folder, ls in folders.items() for f, l in zip(sorted(folder.iterdir()), ls)}
    from moviepy.video.io import ffmpeg_reader  # only the reading of the file is faked
    monkeypatch.setattr(ffmpeg_reader, "ffmpeg_parse_infos", lambda path: {
        "duration": lengths_by_file[Path(path).resolve()], "video_size": (1920, 1080), "video_fps": 30})
    settings.cache_dir = tmp_path / "cache"
    a, b = list(folders)
    settings.accounts = {"one": dataclasses.replace(settings.account(None), name="one", clips=(a,)),
                         "two": dataclasses.replace(settings.account(None), name="two", clips=(a, b))}
    measured = clip_lengths.measure(settings)
    rows = {r["folder"]: r for r in clip_lengths.counts(measured, minimum=1.25)}
    assert rows[a.as_posix()]["usable"] == 2  # 1.3s minus the 0.1s margin is under 1.25
    assert rows[a.as_posix()]["accounts"] == ["one", "two"]
    rows = {r["folder"]: r["usable"] for r in clip_lengths.counts(measured, minimum=3)}
    assert rows == {a.as_posix(): 1, b.as_posix(): 1}  # 3.0 - 0.1 margin is just too short
    rows = {r["folder"]: r["usable"] for r in clip_lengths.counts(measured, minimum=3, speed=0.5)}
    assert rows == {a.as_posix(): 2, b.as_posix(): 2}  # slower footage lasts longer
    # measured once: the cache answers next time
    assert all(l is not None for m in clip_lengths.measure(settings, only_cached=True) for l in m["lengths"])


@pytest.mark.parametrize("section, chance", [
    ("random:\n  repeat_chance: 0\n", 0.0),
    ("random:\n  repeat_penalty: 4\n", 25.0),  # older files keep working
    ("random:\n  repeat_penalty: 2\n", 50.0),
    ("", 25.0),  # not set: the default
])
def test_repeat_chance_from_settings_yaml(copy, section, chance):
    import re
    text = re.sub(r"random:\n  repeat_chance: [0-9.]+\n", section, copy.read_text(encoding="utf-8"))
    copy.write_text(text, encoding="utf-8")
    assert config.load(copy).random_repeat_chance == chance


def test_repeat_chance_can_be_set_to_zero(copy):
    settings = config.load(copy)
    assert se.save({"repeat_chance": "0"}, settings, copy) == [("random.repeat_chance", 25, 0.0)]
    assert config.load(copy).random_repeat_chance == 0
    with pytest.raises(config.ConfigError, match="at most 100"):
        se.save({"repeat_chance": "150"}, config.load(copy), copy)


def test_text_styles_in_one_line_maps(copy):
    before = copy.read_text(encoding="utf-8")
    settings = config.load(copy)
    se.save({"defaults.text.arabic.size": 38, "defaults.text.translation.color": "#ffcc00",
             "themes.dark.shadow_color": "rgb(16, 32, 48)"}, settings, copy)
    account = config.load(copy).account(None)
    assert account.text.arabic.size == 38
    assert account.text.translation.color == "rgb(255, 204, 0)"
    assert account.theme.shadow_color == (16, 32, 48)
    changed = changed_lines(before, copy.read_text(encoding="utf-8"))
    assert len(changed) == 6  # three lines out, three in: nothing else touched
    assert any(l.startswith("+     arabic:       {") for l in changed)  # alignment kept
    # back to the theme colour: the key goes away again
    se.save({"defaults.text.translation.color": None}, config.load(copy), copy)
    assert "color" not in copy.read_text(encoding="utf-8").split("translation:")[-1].split("\n")[0]
    with pytest.raises(config.ConfigError, match="colour"):
        se.save({"defaults.text.arabic.color": "pink"}, config.load(copy), copy)


def test_saved_defaults_are_what_reset_goes_back_to(copy):
    settings = config.load(copy)
    se.save({"min_clip_duration": 3, "defaults.text.arabic.size": 50}, settings, copy)
    se.save_as_defaults(copy)  # these are the defaults now
    settings = config.load(copy)
    assert se.reset_changes(settings, None, copy) == {}
    se.save({"min_clip_duration": 4, "defaults.text.arabic.size": 30}, settings, copy)
    changes = se.reset_changes(config.load(copy), None, copy)
    assert changes == {"defaults.video.min_clip_duration": 3, "defaults.text.arabic.size": 50}
    items = {i["key"]: i for s in se.current_values(config.load(copy), copy) for i in s["settings"]}
    assert items["defaults.text.arabic.size"]["default"] == 50
    assert items["default_account"]["has_default"] is False


def test_preview_settings_leave_the_file_alone(copy):
    before = copy.read_text(encoding="utf-8")
    draft = se.preview_settings({"defaults.text.arabic.size": 20}, config.load(copy), copy)
    assert draft.account(None).text.arabic.size == 20
    assert copy.read_text(encoding="utf-8") == before
    assert not list(copy.parent.glob(".settings.preview*"))


def test_import_takes_only_editor_settings_that_differ(copy, tmp_path):
    other = tmp_path / "exported.yaml"
    se.export_to(other, copy)
    text = other.read_text(encoding="utf-8")
    text = text.replace("min_clip_duration:", "min_clip_duration: 3 #", 1)
    text = text.replace("size: 44", "size: 36", 1)
    text = text.replace("paths:", "paths:\n  output: somewhere_else", 1)  # not an editor setting
    other.write_text(text, encoding="utf-8")
    changes, problems = se.import_changes(other, config.load(copy), copy)
    assert changes == {"defaults.video.min_clip_duration": 3, "defaults.text.arabic.size": 36}
    assert problems == []
    bad = tmp_path / "bad.yaml"
    bad.write_text("defaults:\n  video:\n    clip_speed: fast\n", encoding="utf-8")
    changes, problems = se.import_changes(bad, config.load(copy), copy)
    assert changes == {} and "not a number" in problems[0]
