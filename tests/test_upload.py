import json
from pathlib import Path

import pytest

from qtg import cli, config, upload


@pytest.fixture
def brave(tmp_path, monkeypatch):
    """A fake Brave install with two profiles; records launched commands."""
    exe = tmp_path / "Brave" / "Application" / "brave.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    data = tmp_path / "User Data"
    data.mkdir()
    (data / "Local State").write_text(json.dumps({"profile": {"info_cache": {
        "Default": {"name": "Personal"}, "Profile 1": {"name": "quran_2_listen"},
        "Profile 3": {"name": "Dutch Account"}}}}), encoding="utf-8")
    monkeypatch.setattr(upload, "BRAVE_USER_DATA", str(data))
    launched = []
    monkeypatch.setattr(upload.subprocess, "Popen", lambda cmd, *a, **k: launched.append(cmd))
    monkeypatch.setattr(upload, "play", lambda video: launched.append(["play", str(video)]))
    from qtg import caption
    monkeypatch.setattr(caption, "copy_to_clipboard",
                        lambda text: launched.append(["clipboard", text]))
    return exe, launched


def settings_with(exe):
    settings = config.load()
    settings.upload = config.UploadSettings(browser=str(exe))
    return settings


def test_profile_by_account_name_or_setting(brave):
    exe, _ = brave
    profiles = upload.list_profiles(exe)
    settings = config.load()
    assert upload.resolve_profile(settings.account("quran_2_listen"), profiles).folder == "Profile 1"
    dutch = settings.account("dutch")
    with pytest.raises(config.ConfigError, match="browser_profile"):
        upload.resolve_profile(dutch, profiles)
    dutch = dutch.__class__(**{**dutch.__dict__, "browser_profile": "dutch account"})
    assert upload.resolve_profile(dutch, profiles).folder == "Profile 3"


def test_upload_opens_profile_on_upload_page_and_shows_file(brave, tmp_path):
    exe, launched = brave
    video = tmp_path / "v.mp4"
    video.write_bytes(b"")
    settings = settings_with(exe)
    upload.open_upload_page(settings.upload, settings.account("quran_2_listen"), video)
    assert launched[0] == [str(exe), "--profile-directory=Profile 1", settings.upload.url]
    assert launched[1][-1] == str(video)


@pytest.mark.parametrize("answers, result, deleted, uploaded", [
    (["p", "u"], "done", False, True),
    (["u"], "done", False, True),
    (["a"], "again", False, False),
    ([""], "done", False, False),
    (["x", "d", "u", "a"], "again", True, False),  # 'u' is not offered after deleting
])
def test_review_prompt(brave, tmp_path, monkeypatch, answers, result, deleted, uploaded):
    exe, launched = brave
    video = tmp_path / "v.mp4"
    video.write_bytes(b"")
    video.with_suffix(".plan.json").write_text("{}")
    replies = iter(answers)
    monkeypatch.setattr("builtins.input", lambda prompt: next(replies))
    settings = settings_with(exe)
    assert cli.review(settings, settings.account("quran_2_listen"), video) == result
    assert (["play", str(video)] in launched) == (answers[0] == "p")  # never plays by itself
    assert video.exists() != deleted
    assert any("--profile-directory=Profile 1" in c for c in launched) == uploaded


def test_upload_command_uses_newest_video_and_its_account(brave, tmp_path, monkeypatch):
    exe, launched = brave
    settings = settings_with(exe)
    settings.output_dir = tmp_path / "output"
    older = settings.output_dir / "dutch" / "old.mp4"
    newer = settings.output_dir / "quran_2_listen" / "new.mp4"
    for path in (older, newer):
        path.parent.mkdir(parents=True)
        path.write_bytes(b"")
    import os
    os.utime(older, (1, 1))
    args = cli.parser().parse_args(["upload"])
    assert cli.cmd_upload(settings, args) == 0
    assert launched[0][1] == "--profile-directory=Profile 1"
    assert launched[1][-1] == str(newer)


def test_autoplay_setting(brave, tmp_path, monkeypatch):
    exe, launched = brave
    video = tmp_path / "v.mp4"
    video.write_bytes(b"")
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    settings = settings_with(exe)
    settings.upload = config.UploadSettings(browser=str(exe), autoplay=True)
    cli.review(settings, settings.account("quran_2_listen"), video)
    assert launched == [["play", str(video)]]


@pytest.mark.parametrize("name, expected", [
    ("Al-An'am (6.160-165) - Maher Al-Muaiqly - quran_2_listen en 2026-11-21 21.33.46.mp4",
     "Al-An'am (6:160-165) - Maher Al-Muaiqly"),
    ("Ali 'Imran (3.135-136) - Muhammad Al-Luhaidan - heartfeltrecitations en 2026-11-21 22.09.10.mp4",
     "Ali 'Imran (3:135-136) - Muhammad Al-Luhaidan"),
    ("Al-Ahzab (33.56) - Ahmed Wael - quran_2_listen en 2026-11-21 21.11.35.mp4",
     "Al-Ahzab (33:56) - Ahmed Wael"),
    ("Taha (20.1-9) - Unknown - dutch nl 2026-11-22 10.00.00.mp4", "Taha (20:1-9)"),
    # v1 names had no " - " before the account
    ("As-Saffat (37.149-163) - Umair Shamim quran_2_listen en 21-05-2024 22.02.17.mp4",
     "As-Saffat (37:149-163) - Umair Shamim"),
    ("my renamed video.mp4", "my renamed video"),
])
def test_caption_from_file_name(name, expected):
    from qtg import caption
    settings = config.UploadSettings()
    assert caption.make_caption(Path(name), settings.caption,
                                settings.caption_without_reciter) == expected


def test_upload_copies_the_caption(brave, tmp_path):
    exe, launched = brave
    video = tmp_path / "Al-An'am (6.160-165) - Maher Al-Muaiqly - quran_2_listen en 2026-11-21 21.33.46.mp4"
    video.write_bytes(b"")
    settings = settings_with(exe)
    assert cli.cmd_upload(settings, cli.parser().parse_args(["upload", str(video)])) == 0
    assert ["clipboard", "Al-An'am (6:160-165) - Maher Al-Muaiqly"] in launched
    settings.upload = config.UploadSettings(browser=str(exe), copy_caption=False)
    launched.clear()
    cli.cmd_upload(settings, cli.parser().parse_args(["upload", str(video)]))
    assert not any(c[0] == "clipboard" for c in launched)
