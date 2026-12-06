"""Harvesting background footage: the selection logic, on made-up measurements."""

import json

import numpy as np
import pytest

from qtg import harvest
from qtg.config import HarvestSettings

FPS = 24.0
STEP = 6  # samples every 6 frames = 4 per second


def make_analysis(seconds: float, cuts=(), motion=0.05, people=None, bad=None, luma=None):
    """An Analysis of a made-up movie: plain, bright, moving and empty unless told."""
    frames = int(seconds * FPS)
    samples = -(-frames // STEP)
    delta = np.full(frames, 1.0, np.float32)
    for cut in cuts:
        delta[int(cut * FPS)] = 60.0
    return harvest.Analysis(
        movie="movie.mp4", fps=FPS, width=1920, height=1080, frames=frames, step=STEP,
        delta=delta,
        luma=np.full(frames, 120.0, np.float32) if luma is None else luma,
        motion=np.full(samples, motion, np.float32),
        camera=np.full(samples, motion, np.float32),
        content=np.zeros(samples, np.float32),
        features=np.zeros((-(-samples // 2), 3, 4), np.float16),
        people=np.zeros((samples, 3), np.float32) if people is None else people,
        bad=np.zeros((samples, 3), np.float32) if bad is None else bad,
    )


def sample(t: float) -> int:
    return int(t * FPS / STEP)


SETTINGS = HarvestSettings(min_length=2.0, max_length=15.0, min_motion=0.004, trim=0.25)


def test_find_cuts_hard_and_close_together():
    delta = np.ones(240, np.float32)
    delta[[50, 52, 150]] = [40, 60, 35]  # 50 and 52 are one cut: keep the strongest
    assert harvest.find_cuts(delta, FPS, threshold=27) == [52, 150]


def test_find_cuts_soft_cut_stands_out_from_its_surroundings():
    delta = np.ones(240, np.float32)
    delta[100] = 15  # below the threshold, but far above what is usual around it
    assert harvest.find_cuts(delta, FPS, threshold=27) == [100]


def test_every_shot_becomes_a_clip_without_its_edges():
    selection = harvest.select(make_analysis(20, cuts=[10]), SETTINGS)
    assert selection.shots == 2
    assert len(selection.pieces) == 2
    first, second = selection.pieces
    assert first.start == pytest.approx(0.25, abs=0.05)
    assert first.end == pytest.approx(9.75, abs=0.3)
    assert second.start >= 10.25
    assert all(p.regions == "LCR" and not p.cropped for p in selection.pieces)


def test_still_shots_are_left_out():
    selection = harvest.select(make_analysis(10, motion=0.001), SETTINGS)
    assert selection.pieces == []
    assert selection.rejected == {"still": 1}


def test_short_shots_are_left_out():
    selection = harvest.select(make_analysis(10, cuts=[1, 2]), SETTINGS)
    assert len(selection.pieces) == 1
    assert selection.rejected == {"too short": 2}


def test_long_shots_are_split_evenly():
    selection = harvest.select(make_analysis(40), SETTINGS)
    durations = [p.duration for p in selection.pieces]
    assert len(durations) == 3
    assert max(durations) <= 15.0
    assert max(durations) - min(durations) < 0.6


def test_a_person_in_the_middle_splits_the_shot():
    analysis = make_analysis(20)
    analysis.people[sample(8):sample(12)] = 0.9  # everywhere in the picture
    pieces = harvest.select(analysis, SETTINGS).pieces
    assert len(pieces) == 2
    assert pieces[0].end <= 8.0 and pieces[1].start >= 12.0


def test_a_person_on_one_side_crops_to_the_other_side():
    analysis = make_analysis(10)
    analysis.people[:, 0] = 0.9  # left
    analysis.people[:, 1] = 0.6  # centre
    pieces = harvest.select(analysis, SETTINGS).pieces
    assert [p.regions for p in pieces] == ["R"]
    assert pieces[0].people == pytest.approx(0.0)
    assert harvest.crop_box("R", 1920, 1080) == (840, 1080)


def test_people_everywhere_reject_the_shot():
    analysis = make_analysis(10)
    analysis.people[:] = 0.9
    selection = harvest.select(analysis, SETTINGS)
    assert selection.pieces == [] and selection.rejected == {"people": 1}


def test_dark_and_text_parts_are_left_out():
    luma = np.full(int(30 * FPS), 120.0, np.float32)
    luma[int(10 * FPS):int(14 * FPS)] = 5
    analysis = make_analysis(30, luma=luma)
    analysis.bad[sample(20):sample(24)] = 0.9
    pieces = harvest.select(analysis, SETTINGS).pieces
    for piece in pieces:
        assert not (piece.start < 14 and piece.end > 10)
        assert not (piece.start < 24 and piece.end > 20)
    assert len(pieces) == 3


def test_free_part_shrinking_late_starts_a_new_piece():
    analysis = make_analysis(12)
    analysis.people[sample(6):, 0] = 0.9  # someone walks in on the left after 6 s
    pieces = harvest.select(analysis, SETTINGS).pieces
    assert [p.regions for p in pieces] == ["LCR", "CR"]


def test_crop_box():
    assert harvest.crop_box("LCR", 1920, 1080) is None
    assert harvest.crop_box("L", 1920, 1080) == (0, 1080)
    assert harvest.crop_box("C", 1920, 1080) == (420, 1080)
    assert harvest.crop_box("LC", 1920, 1080) == (0, 1500)
    assert harvest.crop_box("CR", 1920, 1080) == (420, 1500)
    assert harvest.crop_box("L", 1080, 1080) is None  # already square


def test_left_and_right_without_centre_keeps_the_emptier_side():
    people = np.array([[0.3, 0.9, 0.1], [0.3, 0.9, 0.1]])
    assert harvest.contiguous("LR", people) == "R"
    assert harvest.contiguous("LC", people) == "LC"


def test_next_number_continues_after_existing_clips(tmp_path):
    (tmp_path / "Film (3).mp4").touch()
    (tmp_path / "Film (12).mp4").touch()
    (tmp_path / "Other (40).mp4").touch()
    review = tmp_path / "_review"
    review.mkdir()
    (review / "film (13).mp4").touch()
    assert harvest.next_number([tmp_path, review], "Film") == 14
    assert harvest.next_number([tmp_path, review], "New") == 1


def test_review_listing_and_accept(tmp_path):
    review = tmp_path / harvest.REVIEW_FOLDER
    review.mkdir()
    movie = tmp_path / "Film.mp4"
    movie.touch()
    exported = []
    for n in (1, 2, 3):
        path = review / f"Film ({n}).mp4"
        path.write_bytes(b"x")
        exported.append(harvest.Exported(path, harvest.Piece(n * 10, n * 10 + 3, "LCR",
                                                              0.05, 0.1, n)))
    (tmp_path / "Film (2).mp4").write_bytes(b"old")  # already in the clip folder
    harvest.write_review(review, movie, exported)
    assert "Film (3).mp4" in (review / "review.html").read_text(encoding="utf-8")
    assert len(json.loads((review / "review.json").read_text(encoding="utf-8"))) == 3

    (review / "Film (1).mp4").unlink()  # rejected while reviewing
    assert [p.name for p in harvest.pending_from(review, movie)] == ["Film (2).mp4",
                                                                     "Film (3).mp4"]
    moved, problems = harvest.accept(tmp_path)
    assert problems == []
    assert sorted(p.name for p in moved) == ["Film (3).mp4", "Film (4).mp4"]
    assert (tmp_path / "Film (2).mp4").read_bytes() == b"old"
    assert not review.exists()


def test_analysis_survives_saving(tmp_path):
    analysis = make_analysis(5, cuts=[2])
    path = tmp_path / "a.npz"
    analysis.save(path)
    loaded = harvest.Analysis.load(path)
    assert loaded.frames == analysis.frames and loaded.step == STEP
    assert np.array_equal(loaded.delta, analysis.delta)
    assert loaded.features.shape == analysis.features.shape


def test_flow_motion_sees_a_pan():
    rng = np.random.default_rng(0)
    texture = (rng.random((90, 200)) * 255).astype(np.uint8)
    cv2 = pytest.importorskip("cv2")  # optional: pip install -e ".[harvest]"

    texture = cv2.GaussianBlur(texture, (7, 7), 2)
    before, after = texture[:, 20:180], texture[:, 24:184]  # moved 4 px left
    camera, content = harvest.flow_motion(before, after, fps=24, gap=1)
    assert camera == pytest.approx(4 * 24 / 160, rel=0.25)
    assert content < camera / 3
    still_camera, still_content = harvest.flow_motion(before, before, fps=24, gap=1)
    assert still_camera < 0.01 and still_content < 0.01


def test_scores_come_from_features_and_prompts():
    class FakePrompts:
        def score(self, features):
            n = features.shape[0]
            return np.full((n, 3), 0.7, np.float32), np.zeros((n, 3), np.float32)

    analysis = make_analysis(5)
    harvest.score(analysis, FakePrompts())
    assert analysis.people.shape == (len(analysis.motion), 3)
    assert float(analysis.people.max()) == pytest.approx(0.7)


def test_narrowest_crop_still_fills_a_tiktok_video():
    assert harvest.narrowest_width(1920, 1080, 576 / 1024) == 608  # 607.5 rounded up to even
    assert harvest.narrowest_width(500, 1080, 576 / 1024) == 500  # already narrower


@pytest.mark.parametrize("left, right, expected", [
    (0.0, 1.0, None),  # all of it
    (0.4, 0.55, (608, 608)),  # too narrow: widened around its centre
    (0.9, 1.0, (1312, 608)),  # widened, but kept inside the picture
    (0.1, 0.6, (192, 960)),
    (0.6, 0.1, (192, 960)),  # edges in either order
])
def test_free_crop(left, right, expected):
    assert harvest.free_crop(left, right, 1920, 1080, 576 / 1024) == expected


def with_region_motion(analysis, left, centre, right):
    analysis.regions = np.tile(np.array([left, centre, right], np.float32), (len(analysis.motion), 1))
    return analysis


def test_people_moving_next_to_a_still_part_is_not_motion():
    analysis = with_region_motion(make_analysis(10), 0.08, 0.0, 0.0)
    analysis.people[:, 0] = 0.9  # people walking on the left, the rest is a still picture
    selection = harvest.select(analysis, SETTINGS)
    assert selection.pieces == [] and selection.rejected == {"still": 1}


def test_only_the_moving_part_is_kept():
    analysis = with_region_motion(make_analysis(10), 0.0, 0.001, 0.05)  # water on the right
    pieces = harvest.select(analysis, SETTINGS).pieces
    assert [p.regions for p in pieces] == ["R"]
    assert pieces[0].motion == pytest.approx(0.05)


def test_motion_everywhere_keeps_the_whole_picture():
    analysis = with_region_motion(make_analysis(10), 0.03, 0.02, 0.05)
    pieces = harvest.select(analysis, SETTINGS).pieces
    assert [p.regions for p in pieces] == ["LCR"]
    assert pieces[0].motion == pytest.approx(0.02)  # the slowest part counts


def test_flow_motions_per_region():
    cv2 = pytest.importorskip("cv2")  # optional: pip install -e ".[harvest]"

    rng = np.random.default_rng(1)
    texture = cv2.GaussianBlur((rng.random((90, 200)) * 255).astype(np.uint8), (7, 7), 2)
    before = texture[:, 20:180].copy()
    after = before.copy()
    after[:, :50] = texture[:, 24:74]  # only the left part moves
    _, _, (left, centre, right) = harvest.flow_motions(before, after, fps=24, gap=1)
    assert left > 0.2
    assert right < 0.02


def with_detection(analysis, seconds, box, score=0.8):
    """A detected person [x1, y1, x2, y2] (fractions) at these seconds."""
    per_clip_sample = analysis.fps / analysis.step / harvest.CLIP_EVERY
    index = [i for i in range(len(analysis.features)) if seconds[0] <= i / per_clip_sample < seconds[1]]
    analysis.det_index = np.concatenate([analysis.det_index, np.array(index, np.int32)])
    rows = np.tile(np.array([*box, score], np.float32), (len(index), 1))
    analysis.detections = np.concatenate([analysis.detections, rows])
    return analysis


def test_a_detected_person_rules_out_the_parts_it_touches():
    analysis = with_detection(make_analysis(10), (0, 10), (0.05, 0.3, 0.15, 0.9))  # far left
    pieces = harvest.select(analysis, SETTINGS).pieces
    assert [p.regions for p in pieces] == ["CR"]
    middle = with_detection(make_analysis(10), (0, 10), (0.48, 0.3, 0.52, 0.9))  # in all three squares
    assert harvest.select(middle, SETTINGS).pieces == []


def test_unsure_detections_are_ignored_below_the_threshold():
    analysis = with_detection(make_analysis(10), (0, 10), (0.05, 0.3, 0.15, 0.9), score=0.3)
    assert [p.regions for p in harvest.select(analysis, SETTINGS).pieces] == ["LCR"]
    strict = harvest.HarvestSettings(**{**SETTINGS.__dict__, "detector_threshold": 0.25})
    assert [p.regions for p in harvest.select(analysis, strict).pieces] == ["CR"]


def test_people_spans_are_merged_per_clip():
    analysis = with_detection(make_analysis(10), (2, 4), (0.1, 0, 0.2, 1))
    with_detection(analysis, (3, 5), (0.15, 0, 0.3, 1))
    with_detection(analysis, (3, 5), (0.7, 0, 0.8, 1), score=0.2)
    assert harvest.people_spans(analysis, 0, 10, 0.35) == [[0.1, 0.3]]
    assert harvest.people_spans(analysis, 6, 10, 0.35) == []


def test_renamed_clips_still_count_as_the_same_movie(tmp_path):
    for name in ("_Sora no Aosa (3).mp4", "sora no aosa. (7).mp4", "Sora no Aosa(9).mp4",
                 "Other film (50).mp4", "_Kimi no Na wa. (61).mp4"):
        (tmp_path / name).touch()
    assert harvest.next_number([tmp_path], "Sora no Aosa") == 10
    assert harvest.next_number([tmp_path], "Kimi no Na wa") == 62
    assert harvest.next_number([tmp_path], "Sora") == 1  # a different (shorter) name
    assert harvest.same_name("_Film_", "film") and not harvest.same_name("___", "")
