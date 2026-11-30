"""Person detectors, frame sampling and player evidence (no model downloads needed)."""

from __future__ import annotations

import hashlib

import numpy as np
import pytest

from watch_the_goal import detect
from watch_the_goal.vision import ball, detectors, frames, models, players

from conftest import luma_second


def test_sample_frames_lands_on_the_requested_second(media):
    got = dict(frames.sample_frames(str(media["timecode"]), [7.5, 0.5, 3.5, 3.7, 9.5]))
    assert sorted(got) == [0.5, 3.5, 3.7, 7.5, 9.5]
    for t, frame in got.items():
        # OpenCV converts to full-range BGR; undo that to read the luma code.
        y = frame.mean() * 219 / 255 + 16
        assert luma_second(y) == int(t)


def test_sample_frames_applies_phone_rotation(media):
    (_, frame), = frames.sample_frames(str(media["portrait"]), [1.0])
    h, w = frame.shape[:2]
    assert h > w  # displayed upright, not as stored
    assert frame[: h // 10].mean() > 180  # the white marker bar is at the top


def test_window_times_cover_both_ends():
    assert frames.window_times(10, 14, 1.0) == [10.0, 11.0, 12.0, 13.0, 14.0]
    assert frames.window_times(5, 5, 1.0) == [5.0]


def test_tiles_cover_the_frame_with_overlap():
    tiles = detectors.tile_grid(1920, 1080, 2, 2)
    assert len(tiles) == 4
    assert min(t[0] for t in tiles) == 0 and max(t[2] for t in tiles) == 1920
    assert min(t[1] for t in tiles) == 0 and max(t[3] for t in tiles) == 1080
    assert tiles[0][2] > tiles[1][0]  # neighbours overlap


def test_nms_keeps_the_best_of_overlapping_boxes():
    boxes = np.array([[0, 0, 10, 20, 0.9], [1, 1, 11, 21, 0.6], [50, 50, 60, 70, 0.5]], dtype=np.float32)
    kept = detectors.nms(boxes)
    assert len(kept) == 2 and kept[:, 4].max() == pytest.approx(0.9)


def test_yolox_decode_maps_a_grid_cell_back_to_pixels():
    det = detectors.YoloxPersons.__new__(detectors.YoloxPersons)
    detectors._Base.__init__(det, threshold=0.3)
    det.size, det.strides = 640, (8, 16, 32)
    grids, strides = [], []
    for s in det.strides:
        n = det.size // s
        xv, yv = np.meshgrid(np.arange(n), np.arange(n))
        grids.append(np.stack((xv, yv), 2).reshape(-1, 2))
        strides.append(np.full((n * n, 1), s))
    det.grids = np.concatenate(grids).astype(np.float32)
    det.expanded = np.concatenate(strides).astype(np.float32)
    out = np.zeros((len(det.grids), 85), dtype=np.float32)
    cell = 80 * 10 + 20  # stride 8, column 20, row 10
    out[cell, :4] = [0.5, 0.5, np.log(2.0), np.log(4.0)]  # 16 x 32 px box centred in the cell
    out[cell, 4], out[cell, 5] = 0.9, 0.9  # objectness, person
    out[cell + 1, 4], out[cell + 1, 6] = 0.9, 0.9  # a bicycle, ignored
    out[cell + 2, :4] = [0.5, 0.5, 0.0, 0.0]  # 8 x 8 px
    out[cell + 2, 4], out[cell + 2, 5 + 32] = 0.8, 0.5  # a sports ball
    boxes, balls = det.decode(out, ratio=0.5)  # frame was twice the input size
    assert boxes.shape == (1, 5)
    assert balls.shape == (1, 5) and balls[0, 4] == pytest.approx(0.4)
    assert (balls[0, 0] + balls[0, 2]) / 2 == pytest.approx(22.5 * 8 * 2)
    x0, y0, x1, y1, score = boxes[0]
    assert (x0, y0, x1, y1) == pytest.approx(((20.5 * 8 - 8) * 2, (10.5 * 8 - 16) * 2,
                                              (20.5 * 8 + 8) * 2, (10.5 * 8 + 16) * 2))
    assert score == pytest.approx(0.81)


def test_rfdetr_decode_keeps_people_only():
    det = detectors.RfDetrNanoPersons.__new__(detectors.RfDetrNanoPersons)
    detectors._Base.__init__(det, threshold=0.5)
    boxes = np.array([[0.5, 0.5, 0.1, 0.2], [0.2, 0.2, 0.1, 0.1]], dtype=np.float32)
    logits = np.full((2, 91), -10.0, dtype=np.float32)
    logits[0, 1] = 3.0  # person
    logits[1, 2] = 3.0  # bicycle
    out, balls = det.decode(boxes, logits, 1000, 500)
    assert out.shape == (1, 5)
    assert out[0, :4] == pytest.approx([450, 200, 550, 300])
    assert balls.shape == (0, 5)
    logits[1, 37] = 0.0  # a sports ball at 50%
    _, balls = det.decode(boxes, logits, 1000, 500)
    assert balls.shape == (1, 5) and balls[0, 4] == pytest.approx(0.5)


def test_detect_keeps_people_and_detect_balls_keeps_balls():
    class Fake(detectors._Base):
        def _infer(self, image):
            people = np.array([[0, 0, 10, 20, 0.9]], dtype=np.float32)
            balls = np.array([[4, 4, 10, 10, 0.5]], dtype=np.float32)
            return people, balls

    for tiles in ((1, 1), (2, 1)):
        det = Fake(0.3, tiles=tiles)
        frame = np.zeros((100, 200, 3), np.uint8)
        assert det.detect(frame)[0, 4] == pytest.approx(0.9)
        assert det.detect_balls(frame)[:, 4].tolist() == pytest.approx([0.5])


def test_missing_model_says_how_to_get_it(tmp_path, monkeypatch):
    monkeypatch.setenv("WTG_MODEL_DIR", str(tmp_path))
    with pytest.raises(models.ModelUnavailable, match="models download yolox"):
        detectors.load("yolox")
    assert all(not m["downloaded"] for m in models.status())


def test_download_verifies_the_checksum(tmp_path, monkeypatch):
    payload = b"not really a model"
    src = tmp_path / "remote.onnx"
    src.write_bytes(payload)
    monkeypatch.setenv("WTG_MODEL_DIR", str(tmp_path / "models"))
    good = models.ModelFile("yolox", "y.onnx", src.as_uri(), hashlib.sha256(payload).hexdigest(),
                            len(payload), "Apache-2.0", "test", "test")
    monkeypatch.setitem(models.MODELS, "yolox", good)
    assert models.download("yolox").read_bytes() == payload
    assert models.require("yolox").exists()

    bad = models.ModelFile("yolox", "z.onnx", src.as_uri(), "0" * 64, len(payload), "x", "x", "x")
    monkeypatch.setitem(models.MODELS, "yolox", bad)
    with pytest.raises(models.ModelUnavailable, match="checksum"):
        models.download("yolox")
    assert not (tmp_path / "models" / "z.onnx").exists()


# --------------------------------------------------------------------------
# Player evidence

GOAL = {"x": 0.0, "y": 0.4, "w": 0.1, "h": 0.2}  # left goal mouth in a 1000 x 500 frame


def box(cx, foot_y, h=40, score=0.9):
    return [cx - h / 4, foot_y - h, cx + h / 4, foot_y, score]


def test_near_goal_counts_feet_in_the_widened_goal_box():
    boxes = np.array([box(50, 250), box(140, 260), box(600, 250), box(20, 150)], dtype=np.float32)
    # Box spans x 0-100, y 200-300; widened by half: x -50-150, y 150-350.
    assert players.near_goal(boxes, GOAL, 1000, 500) == 3
    assert players.near_goal(boxes, GOAL, 1000, 500, margin=0.0) == 1


def test_bunch_finds_the_tightest_group():
    group = [box(500 + 15 * i, 300) for i in range(5)]
    alone = [box(50, 100), box(950, 450)]
    assert players.bunch(np.array(group + alone, dtype=np.float32)) == 5
    assert players.bunch(np.zeros((0, 5))) == 0


def test_lens_blocked_needs_a_big_person_over_the_goal():
    near_camera = np.array([[0, 100, 120, 480, 0.9]], dtype=np.float32)  # 380 px of a 500 px frame
    far_player = np.array([box(50, 260)], dtype=np.float32)
    assert players.lens_blocked(near_camera, GOAL, 1000, 500)
    assert not players.lens_blocked(far_player, GOAL, 1000, 500)
    assert not players.lens_blocked(near_camera, {"x": 0.8, "y": 0.4, "w": 0.1, "h": 0.2}, 1000, 500)


class FakeDetector:
    """Returns three players in the goal box after ``crowd_after`` seconds into the window."""

    name = "fake"

    def __init__(self):
        self.calls = 0

    def detect(self, frame):
        self.calls += 1
        h, w = frame.shape[:2]
        if frame.mean() > 100:  # bright frames: crowd the goal
            return np.array([box(0.05 * w, 0.5 * h, h * 0.1)] * 1 + [box(0.06 * w, 0.52 * h, h * 0.1),
                            box(0.04 * w, 0.55 * h, h * 0.1)], dtype=np.float32)
        return np.array([box(0.6 * w, 0.5 * h, h * 0.1)], dtype=np.float32)


def test_measure_reports_peaks_against_the_recording_typical(media):
    det = FakeDetector()
    # The "long" fixture brightens by 20 luma per second: frames after ~5 s are "bright".
    evidence, stats = players.measure(str(media["long"]), 130.0, [3.0, 100.0], det, [GOAL], ["left goal"])
    assert stats["frames"] == det.calls > 0
    early, late = evidence
    assert early.frames == 6  # window clipped at the start of the file: 0-5 s
    assert late.frames == 9  # 94-102 s at one frame a second
    assert late.near_goal_peak == 3 and late.near_goal_label == "left goal"
    assert late.near_goal_t == 94.0  # first frame at the peak
    assert early.near_goal_peak <= late.near_goal_peak


# --------------------------------------------------------------------------
# Ball tracking

LEFT_GOAL = {"x": 0.0, "y": 0.4, "w": 0.1, "h": 0.2}  # normalised


def ball_box(x, y, w=1000, h=500, side=8, score=0.5):
    """A ball box centred at normalised (x, y) in a w x h frame."""
    return [x * w - side / 2, y * h - side / 2, x * w + side / 2, y * h + side / 2, score]


def frames_from(path, fps=5.0, w=1000, h=500):
    """(t, boxes, w, h) per sample from a list of normalised positions (None = not seen)."""
    out = []
    for i, pos in enumerate(path):
        boxes = np.array([ball_box(*pos)] if pos else [], dtype=np.float32).reshape(-1, 5)
        out.append((round(i / fps, 3), boxes, w, h))
    return out


def test_ball_shot_into_the_goal_is_found():
    # Rolls in from midfield, crosses into the goal box, then is hidden in the net.
    path = [(0.4, 0.5), (0.34, 0.5), (0.28, 0.5), (0.22, 0.5), (0.16, 0.5), (0.09, 0.5), (0.05, 0.5), None, None]
    ev = ball.measure(frames_from(path), [LEFT_GOAL], ["left goal"])
    assert ev.into_goal_t == pytest.approx(1.0) and ev.into_goal_label == "left goal"
    assert ev.seen == 7 and ev.frames == 9


def test_one_stray_detection_outside_does_not_undo_a_goal():
    # In, then a white sock outside the box for one frame, then the ball resting in the net.
    path = [(0.3, 0.5), (0.24, 0.5), (0.18, 0.5), (0.12, 0.5), (0.06, 0.5), (0.14, 0.5), (0.05, 0.5), (0.05, 0.5)]
    assert ball.measure(frames_from(path), [LEFT_GOAL]).into_goal_t == pytest.approx(0.8)


def test_ball_lying_in_the_net_all_along_is_not_a_goal():
    path = [(0.05, 0.5)] * 10
    assert ball.measure(frames_from(path), [LEFT_GOAL]).into_goal_t is None


def test_ball_still_in_the_net_from_the_last_goal_is_not_a_new_one():
    # The old ball rests in the net; another detection outside "approaches" it.
    rows = []
    for i in range(10):
        boxes = [ball_box(0.05, 0.5)]
        if 3 <= i <= 6:
            boxes.append(ball_box(0.3 - 0.06 * (i - 3), 0.5))
        rows.append((i / 5.0, np.array(boxes, dtype=np.float32), 1000, 500))
    assert ball.measure(rows, [LEFT_GOAL]).into_goal_t is None


def test_a_weak_track_into_the_goal_does_not_outvote_the_ball_going_wide():
    # The ball (strong) rolls past the post below the box; a sock (weak) wanders into it.
    rows = []
    for i in range(10):
        boxes = [ball_box(0.3 - 0.03 * i, 0.68, score=0.7)]
        if 2 <= i <= 6:
            boxes.append(ball_box(0.2 - 0.03 * (i - 2), 0.55, score=0.2))
        rows.append((i / 5.0, np.array(boxes, dtype=np.float32), 1000, 500))
    ev = ball.measure(rows, [LEFT_GOAL])
    assert len(ev.tracks) == 2 and ev.into_goal_t is None


def test_ball_flying_through_the_goal_box_is_not_a_goal():
    # A cross: in from the right, through the box, back out the top within a second.
    path = [(0.25, 0.5), (0.2, 0.5), (0.15, 0.5), (0.1, 0.48), (0.05, 0.45), (0.05, 0.35), (0.05, 0.27), (0.05, 0.2)]
    assert ball.measure(frames_from(path), [LEFT_GOAL]).into_goal_t is None


def test_teleporting_detections_are_not_linked():
    # A ball far away, then a different "ball" (a white shoe) in the goal: too far to be the same ball.
    path = [(0.9, 0.5), (0.9, 0.5), (0.9, 0.5), (0.05, 0.5), (0.05, 0.5), (0.05, 0.5)]
    ev = ball.measure(frames_from(path, fps=10.0), [LEFT_GOAL])
    assert ev.into_goal_t is None
    assert len(ev.tracks) == 2


def test_big_round_things_are_not_balls():
    boxes = np.array([ball_box(0.5, 0.5, side=120)], dtype=np.float32)  # a head near the camera
    assert ball.points(0.0, boxes, 1000, 500) == []


def test_no_goal_marked_means_no_ball_evidence():
    path = [(0.5, 0.5), (0.3, 0.5), (0.1, 0.5), (0.05, 0.5)]
    assert ball.measure(frames_from(path), []).into_goal_t is None


def test_ball_into_goal_boosts_tags_and_anchors_the_moment():
    m = detect.Moment(anchor=100.0, start=90.0, end=106.0, reasons=["motion near the marked left goal"],
                      kinds=["goal"], strength=1.0)
    plain = players.PlayerEvidence()
    scored = players.PlayerEvidence(ball=ball.BallEvidence(into_goal_t=103.4, into_goal_label="left goal"))
    other = detect.Moment(anchor=50.0, start=40.0, end=56.0, kinds=["goal"], strength=1.0)
    kept = detect.apply_player_evidence([m, other], [scored, plain], post_roll=4.0, duration=600)
    assert kept[0].strength == pytest.approx(1.0 + detect.BALL_IN_BOOST)
    assert "ball went into the left goal" in kept[0].reasons
    assert kept[0].anchor == pytest.approx(103.4) and kept[0].start <= 103.4 <= kept[0].end - 2.0
    assert detect.suggestion_tags(kept[0].kinds) == ["goal"]
    assert detect.suggestion_tags(kept[1].kinds) == ["shot"]
    # A review that saw a save outranks the ball; one that saw nothing clears it.
    assert detect.suggestion_tags(kept[0].kinds, "save") == ["shot"]
    assert detect.suggestion_tags(kept[0].kinds, "other") == []
    assert detect.kinds_from_reasons(kept[0].reasons) == ["goal", "ball_in"]


def test_blocked_lens_ignores_the_ball():
    m = detect.Moment(anchor=100.0, start=90.0, end=106.0, kinds=["goal", "audio"], strength=2.0)
    ev = players.PlayerEvidence(lens_blocked=True,
                                ball=ball.BallEvidence(into_goal_t=101.0, into_goal_label="left goal"))
    out = detect.apply_player_evidence([m], [ev], post_roll=4.0, duration=600)
    assert "ball_in" not in out[0].kinds


def test_measure_follows_the_ball_only_into_the_goals_asked_for(media):
    class Seen:
        name = "fake"

        def __init__(self):
            self.people, self.crops = 0, []

        def detect(self, frame):
            self.people += 1
            return np.zeros((0, 5), np.float32)

        def detect_balls(self, image):
            self.crops.append(image.shape[:2])
            return np.zeros((0, 5), np.float32)

    det = Seen()
    evidence, stats = players.measure(str(media["timecode"]), 10.0, [5.0], det, [LEFT_GOAL], ["left goal"])
    assert evidence[0].ball is None and det.crops == [] and stats["ball_frames"] == 0
    people = det.people
    evidence, stats = players.measure(str(media["timecode"]), 10.0, [5.0], det, [LEFT_GOAL], ["left goal"],
                                      ball_areas=[[0]])
    assert evidence[0].ball is not None and evidence[0].ball.into_goal_t is None
    assert stats["ball_frames"] == len(det.crops) > 0
    assert det.people == 2 * people  # the ball frames don't add person passes
    assert evidence[0].frames == len(frames.window_times(0.0, 7.0, players.WINDOW_FPS))
    h, w = det.crops[0]
    assert w < 0.5 * evidence[0].detections[0].width  # only the area around the goal


def test_crop_widens_the_goal_box_and_stays_in_the_frame():
    assert ball.crop(LEFT_GOAL, 1000, 500) == (0, 100, 200, 400)
    assert ball.crop({"x": 0.9, "y": 0.0, "w": 0.1, "h": 0.2}, 1000, 500) == (800, 0, 1000, 200)


def test_pipeline_follows_the_ball_only_where_the_goal_mouth_moved():
    from watch_the_goal import pipeline

    labels = ["left goal", "right goal"]
    shot = detect.Moment(1, 0, 2, reasons=["motion near the marked right goal"], kinds=["goal"])
    loud = detect.Moment(1, 0, 2, reasons=["crowd noise +12 dB"], kinds=["audio"])
    assert pipeline.ball_areas(shot, labels) == [1]
    assert pipeline.ball_areas(loud, labels) == []
