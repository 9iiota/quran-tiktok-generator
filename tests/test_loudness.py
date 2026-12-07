import dataclasses
import subprocess
from types import SimpleNamespace

import pytest

from qtg import config, loudness, render
from qtg import settings_editor as se
from qtg.ffmpeg import ffmpeg


def make_audio(path, source, filters="anull", channels=2):
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", source, "-af", filters,
                    "-ar", "44100", "-ac", str(channels), str(path)], check=True)
    return path


def noise(path, volume, channels=2):
    return make_audio(path, "anoisesrc=color=pink:seed=1:duration=8:amplitude=0.5",
                      f"volume={volume}dB", channels)


@pytest.mark.parametrize("volume", [-18, 0])
@pytest.mark.parametrize("channels", [1, 2])
def test_quiet_and_loud_recordings_end_up_equally_loud(tmp_path, volume, channels):
    source = noise(tmp_path / "in.wav", volume, channels)
    loudness.normalize(source, tmp_path / "out.wav", -20)
    assert loudness.measure(tmp_path / "out.wav").integrated == pytest.approx(-20, abs=0.5)


def test_peaks_stay_below_the_ceiling(tmp_path):
    # Quiet noise with short loud bursts: the gain it needs would push the bursts over 0 dB.
    source = make_audio(tmp_path / "in.wav", "anoisesrc=color=pink:seed=1:duration=8:amplitude=0.5",
                        "volume='if(lt(mod(t,2),0.02),1,0.05)':eval=frame")
    assert loudness.normalize(source, tmp_path / "out.wav", -14) > 0
    before = loudness.measure(source)
    assert before.peak + loudness.gain_for(before, -14) > 0  # it would have clipped
    assert loudness.measure(tmp_path / "out.wav").peak <= loudness.PEAK_CEILING + 0.5


def test_only_the_part_in_the_video_counts(tmp_path):
    # 4 loud seconds, then 4 quiet ones.
    source = make_audio(tmp_path / "in.wav", "anoisesrc=color=pink:seed=1:duration=8:amplitude=0.5",
                        "volume='if(lt(t,4),1,0.2)':eval=frame")
    loudness.normalize(source, tmp_path / "out.wav", -20, 4, 7.5)
    assert loudness.measure(tmp_path / "out.wav").integrated == pytest.approx(-20, abs=0.5)


def test_silence_is_left_alone(tmp_path):
    source = make_audio(tmp_path / "in.wav", "anullsrc=duration=4")
    assert loudness.normalize(source, tmp_path / "out.wav", -14) == 0
    assert (tmp_path / "out.wav").is_file()


def test_almost_silent_audio_is_not_boosted_without_limit():
    assert loudness.gain_for(loudness.Loudness(-60, -50), -14) == loudness.MAX_BOOST


def test_unreadable_audio_is_explained(tmp_path):
    (tmp_path / "in.mp3").write_bytes(b"not audio")
    with pytest.raises(ValueError, match="in.mp3"):
        loudness.normalize(tmp_path / "in.mp3", tmp_path / "out.wav", -14)


@pytest.mark.parametrize("target", [-20, None])
def test_render_uses_the_setting(tmp_path, target):
    source = noise(tmp_path / "in.wav", -18)
    job = SimpleNamespace(audio_path=source, timeline=SimpleNamespace(audio_start=1.0, audio_end=6.0),
                          account=SimpleNamespace(video=config.VideoSettings(loudness=target)))
    sources = []
    clip = render._audio(job, tmp_path, sources)
    try:
        assert clip.duration == pytest.approx(5, abs=0.02)
        assert (tmp_path / "audio.wav").is_file() == (target is not None)
    finally:
        for s in sources:
            s.close()


def test_loudness_is_validated():
    assert config.VideoSettings().loudness == -14
    with pytest.raises(config.ConfigError, match="loudness"):
        dataclasses.replace(config.VideoSettings(), loudness=3)


def test_can_be_set_in_a_settings_file_that_lacks_it(tmp_path):
    text = (config.ROOT / config.EXAMPLE_NAME).read_text(encoding="utf-8")
    path = tmp_path / "settings.yaml"
    path.write_text("".join(l for l in text.splitlines(True) if not l.strip().startswith("loudness:")),
                    encoding="utf-8")
    for value in (-16.0, None):
        se.save({"defaults.video.loudness": value}, config.load(path), path)
        assert config.load(path).account(None).video.loudness == value
