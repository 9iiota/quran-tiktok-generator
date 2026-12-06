import pytest

from qtg import background


def test_disabled_clips_are_never_used(tmp_path):
    for name in ("a.mp4", "b.mp4", "c.MP4", "notes.txt"):
        (tmp_path / name).write_bytes(b"")
    assert [p.name for p in background.find_clips((tmp_path,))] == ["a.mp4", "b.mp4", "c.MP4"]
    background.set_disabled_clips(tmp_path, {"b.mp4", "c.MP4"})
    assert [p.name for p in background.find_clips((tmp_path,))] == ["a.mp4"]
    assert len(background.all_clips(tmp_path)) == 3
    background.set_disabled_clips(tmp_path, {"a.mp4", "b.mp4", "c.MP4"})
    with pytest.raises(FileNotFoundError, match="enabled"):
        background.find_clips((tmp_path,))
    background.set_disabled_clips(tmp_path, set())
    assert not (tmp_path / background.DISABLED_FILE).exists()
