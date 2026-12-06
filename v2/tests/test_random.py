import random
from collections import Counter
from pathlib import Path

import pytest

from qtg import cli, config, randomizer
from qtg.library import Library


def make_library(root: Path, folders: dict[str, str]) -> Path:
    for name, videos in folders.items():
        folder = root / "Reciter" / name
        folder.mkdir(parents=True)
        (folder / "chapter.csv").write_text("verse,ar\n1:1,a\n1:2,b\n1:3,c\n", encoding="utf-8")
        (folder / "videos.yaml").write_text(videos, encoding="utf-8")
        (folder / "Markers.csv").write_text(
            "Name\tStart\tDuration\tTime Format\tType\n"
            + "".join(f"M\t0:{t:02d}.000\t0\tdecimal\tCue\n" for t in (0, 5, 10, 15)),
            encoding="utf-8")
    return root


@pytest.fixture
def setup(tmp_path):
    library = make_library(tmp_path / "surahs", {
        "Al-Fatihah (1.1-3)": "videos:\n  - verses: 1-2\n  - verses: 3\n",
        "Al-Fatihah (1.1-2)": "videos: []\n",  # no list: one whole-recitation video
    })
    settings = config.load()
    settings.recitations_dir = library
    settings.history_file = tmp_path / "history.json"
    settings.cache_dir = tmp_path / "cache"
    return settings


def test_candidates_cover_every_listed_video(setup):
    pool = randomizer.candidates(Library(setup.recitations_dir).recitations(),
                                 setup.recitations_dir)
    assert sorted(c.key for c in pool) == [
        "Reciter/Al-Fatihah (1.1-2) | 1-3",
        "Reciter/Al-Fatihah (1.1-3) | 1-2",
        "Reciter/Al-Fatihah (1.1-3) | 3",
    ]


def test_chance_drops_per_extra_time_made(setup):
    pool = randomizer.candidates(Library(setup.recitations_dir).recitations(),
                                 setup.recitations_dir)
    history = randomizer.History(setup.history_file)
    history.add("acc", pool[0].key)
    history.add("acc", pool[0].key)
    history.add("acc", pool[1].key)
    assert randomizer.weights(pool, history, "acc") == [1 / 16, 1 / 4, 1.0]
    assert randomizer.weights(pool, history, "acc", repeat_chance=0.5) == [0.25, 0.5, 1.0]
    # Counts are per account and survive a reload.
    reloaded = randomizer.History(setup.history_file)
    assert reloaded.count("acc", pool[0].key) == 2
    assert reloaded.count("other", pool[0].key) == 0


def test_picks_even_out_over_time(setup):
    pool = [randomizer.Candidate(None, None, f"video {i}") for i in range(30)]
    history = randomizer.History(setup.history_file)
    rng = random.Random(1)
    for _ in range(300):
        history.data.setdefault("acc", {})
        choice = randomizer.pick(pool, history, "acc", rng)
        history.data["acc"][choice.key] = history.count("acc", choice.key) + 1
    counts = [history.count("acc", c.key) for c in pool]
    assert max(counts) - min(counts) <= 3  # pure random would spread far wider


def test_no_track_ignores_the_history(setup, monkeypatch):
    pool = randomizer.candidates(Library(setup.recitations_dir).recitations(),
                                 setup.recitations_dir)
    history = randomizer.History(setup.history_file)
    for _ in range(10):  # makes the first two videos ~1,000,000x less likely when tracked
        history.add(setup.account(None).name, pool[0].key)
        history.add(setup.account(None).name, pool[1].key)
    picked = Counter()
    for _ in range(300):
        args = cli.parser().parse_args(["make", "--random", "--no-track"])
        picked[cli.pick_random(setup, args).key] += 1
    assert all(picked[c.key] > 60 for c in pool)  # about 100 each
    tracked = cli.parser().parse_args(["make", "--random"])
    assert all(cli.pick_random(setup, tracked).key == pool[2].key for _ in range(50))


@pytest.mark.parametrize("flags, kept, counted", [
    ([], True, 1),
    (["--no-track"], True, 0),
    ([], False, 0),  # deleted with 'd': not counted
    (["--dry-run"], True, 0),
])
def test_make_random_tracks_kept_videos(setup, tmp_path, monkeypatch, flags, kept, counted):
    def fake_make_one(settings, recitation, spec, args):
        if args.dry_run:
            return None
        video = tmp_path / "out.mp4"
        if kept:
            video.write_bytes(b"")
        return video

    monkeypatch.setattr(cli, "make_one", fake_make_one)
    args = cli.parser().parse_args(["make", "--random", "--no-input", *flags])
    assert cli.cmd_make(setup, args) == 0
    history = randomizer.History(setup.history_file)
    account = setup.account(None).name
    assert sum(history.data.get(account, {}).values()) == counted


def test_n_at_the_question_means_not_counted(setup, tmp_path, monkeypatch):
    def fake_make_one(settings, recitation, spec, args):
        video = tmp_path / "out.mp4"
        video.write_bytes(b"")
        return video

    monkeypatch.setattr(cli, "make_one", fake_make_one)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    asked = []
    monkeypatch.setattr(cli, "review", lambda s, a, v, countable=False: asked.append(countable) or "uncounted")
    args = cli.parser().parse_args(["make", "--random"])
    assert cli.cmd_make(setup, args) == 0
    assert asked == [True]
    assert randomizer.History(setup.history_file).data == {}


def test_review_offers_n_only_for_counted_random_picks(tmp_path, monkeypatch):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"")
    settings = config.load()
    settings.upload = config.UploadSettings(beep=False)
    prompts = []
    replies = iter(["n", "n", ""])
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or next(replies))
    assert cli.review(settings, settings.account(None), video, countable=True) == "uncounted"
    assert "[n]" in prompts[0]
    assert cli.review(settings, settings.account(None), video, countable=False) == "done"
    assert "[n]" not in prompts[1]


def test_undo_takes_back_recent_picks_in_order(setup):
    history = randomizer.History(setup.history_file)
    history.record("acc", "a")
    history.record("acc", "b")
    history.record("acc", "a")
    history = randomizer.History(setup.history_file)  # survives a reload
    assert history.undo() == ("acc", "a")
    assert history.undo() == ("acc", "b")
    assert (history.count("acc", "a"), history.count("acc", "b")) == (1, 0)
    assert history.undo() == ("acc", "a")
    assert history.undo() is None


def test_count_undo_command(setup):
    history = randomizer.History(setup.history_file)
    history.record("quran_2_listen", "x")
    args = cli.parser().parse_args(["count", "--undo"])
    assert cli.cmd_count(setup, args) == 0
    assert randomizer.History(setup.history_file).count("quran_2_listen", "x") == 0


def test_old_history_files_still_load(setup):
    setup.history_file.write_text('{"heartfeltrecitations": {"v | 1-2": 1}}', encoding="utf-8")
    history = randomizer.History(setup.history_file)
    assert history.count("heartfeltrecitations", "v | 1-2") == 1
    assert history.undo() is None  # counted before undo existed: use 'count ... --add -1'
    assert history.count("heartfeltrecitations", "v | 1-2") == 1


@pytest.mark.parametrize("words, review_answer, yes_no, asked, counted", [
    (["fatihah", "(1.1-3)", "1-2"], "done", "y", True, 1),   # listed video, said yes
    (["fatihah", "(1.1-3)", "1-2"], "done", "", True, 0),    # Enter = no
    (["fatihah", "(1.1-3)", "1-3"], "done", "y", False, 0),  # not in videos.yaml: never asked
    (["fatihah", "(1.1-2)"], "done", "y", True, 1),          # no list: the whole recitation
])
def test_normal_make_asks_before_counting(setup, tmp_path, monkeypatch, words, review_answer,
                                          yes_no, asked, counted):
    def fake_make_one(settings, recitation, spec, args):
        video = tmp_path / "out.mp4"
        video.write_bytes(b"")
        return video

    questions = []
    monkeypatch.setattr(cli, "make_one", fake_make_one)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli, "review", lambda s, a, v, countable=False: review_answer)
    monkeypatch.setattr("builtins.input", lambda prompt: questions.append(prompt) or yes_no)
    assert cli.cmd_make(setup, cli.parser().parse_args(["make", *words])) == 0
    assert bool(questions) == asked
    history = randomizer.History(setup.history_file)
    assert sum(history.data.get(setup.account(None).name, {}).values()) == counted
    if counted:
        assert history.undo() is not None  # and it can be undone


def test_normal_make_does_not_ask_when_deleted_or_not_reviewing(setup, tmp_path, monkeypatch):
    def fake_make_one(settings, recitation, spec, args):
        return tmp_path / "deleted.mp4"  # the file is gone, as after 'd'

    monkeypatch.setattr(cli, "make_one", fake_make_one)
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli, "review", lambda s, a, v, countable=False: "done")
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("should not ask"))
    assert cli.cmd_make(setup, cli.parser().parse_args(["make", "fatihah", "(1.1-3)", "1-2"])) == 0
    assert cli.cmd_make(setup, cli.parser().parse_args(
        ["make", "fatihah", "(1.1-3)", "1-2", "--no-review"])) == 0


def test_never_pick_gives_zero_chance_everywhere(setup):
    pool = randomizer.candidates(Library(setup.recitations_dir).recitations(), setup.recitations_dir)
    history = randomizer.History(setup.history_file)
    banned = pool[0].key
    history.set_never(banned)
    history = randomizer.History(setup.history_file)  # stored on disk
    assert history.is_never(banned)
    assert randomizer.weights(pool, history, "acc")[0] == 0
    rng = random.Random(4)
    assert all(randomizer.pick(pool, history, "acc", rng).key != banned for _ in range(200))
    for account in ("quran_2_listen", "dutch"):  # every account, also with --no-track
        for flags in ([], ["--no-track"]):
            args = cli.parser().parse_args(["make", "--random", "--account", account, *flags])
            assert all(cli.pick_random(setup, args).key != banned for _ in range(60))
    history.set_never(banned, False)
    assert not randomizer.History(setup.history_file).is_never(banned)


def test_never_pick_everything_is_a_clear_error(setup):
    pool = randomizer.candidates(Library(setup.recitations_dir).recitations(), setup.recitations_dir)
    history = randomizer.History(setup.history_file)
    for candidate in pool:
        history.set_never(candidate.key)
    with pytest.raises(ValueError, match="never pick"):
        randomizer.pick(pool, history, "acc")


def test_count_command_never_and_allow(setup):
    def run(*argv):
        assert cli.cmd_count(setup, cli.parser().parse_args(["count", "fatihah", "(1.1-3)", "1-2", *argv])) == 0
        return randomizer.History(setup.history_file)

    key = "Reciter/Al-Fatihah (1.1-3) | 1-2"
    assert run("--never").is_never(key)
    assert not run("--allow").is_never(key)


def test_zero_repeat_chance_waits_until_every_video_caught_up(setup):
    pool = randomizer.candidates(Library(setup.recitations_dir).recitations(), setup.recitations_dir)
    history = randomizer.History(setup.history_file)
    history.record("acc", pool[0].key)  # made once; the other two never
    assert randomizer.weights(pool, history, "acc", repeat_chance=0) == [0.0, 1.0, 1.0]
    rng = random.Random(7)
    assert all(randomizer.pick(pool, history, "acc", rng, repeat_chance=0).key != pool[0].key
               for _ in range(300))
    for candidate in pool[1:]:  # now every video was made once: all equal again
        history.record("acc", candidate.key)
    assert randomizer.weights(pool, history, "acc", repeat_chance=0) == [1.0, 1.0, 1.0]


def test_strict_order_over_many_picks(setup):
    """With 0 %, picks go round: nobody is made twice before everyone was made once."""
    pool = [randomizer.Candidate(None, None, f"video {i}") for i in range(12)]
    history = randomizer.History(setup.history_file)
    rng = random.Random(2)
    for _ in range(36):
        choice = randomizer.pick(pool, history, "acc", rng, repeat_chance=0)
        history.data.setdefault("acc", {})
        history.data["acc"][choice.key] = history.count("acc", choice.key) + 1
        counts = [history.count("acc", c.key) for c in pool]
        assert max(counts) - min(counts) <= 1
