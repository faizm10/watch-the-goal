"""Choosing the match ball among everything in a wide shot that looks like one."""

import cv2
import numpy as np

from watch_the_goal.replay import ball


def spot(u, v, confidence, **links):
    return dict(u=u, v=v, confidence=confidence, **links)


def picks(rows, fps=2):
    chosen = ball.choose([dict(balls=b) for b in rows], fps, "yolox")
    return [p and round(p["u"], 3) for p in chosen]


def scene(x, noise):
    """A pitch texture seen by a camera panned to x, with room to pan."""
    return cv2.cvtColor(noise[:, x : x + 960], cv2.COLOR_GRAY2BGR)


def texture():
    noise = np.random.default_rng(1).integers(0, 255, (54, 160), dtype=np.uint8)
    return cv2.resize(noise, (1600, 540), interpolation=cv2.INTER_NEAREST)


def test_an_object_left_beside_the_pitch_is_not_the_ball():
    # The camera pans, so the bag moves on screen while staying on the ground.
    # The real ball is fainter than the bag and moves over the ground.
    noise = texture()
    ground = ball.Ground(2)
    rows = []
    for n in range(20):
        pan = 10 * n
        balls = [
            spot((700 - pan) / 960, 0.5, 0.9),
            spot((250 + 30 * n - pan) / 960, 0.8, 0.3),
        ]
        ground.compare(n, scene(pan, noise), [], balls, n == 0)
        rows.append(dict(balls=balls))
    chosen = ball.choose(rows, 2, "yolox")
    assert all(p["v"] == 0.8 for p in chosen)
    assert set(chosen[0]) == {"u", "v", "confidence"}


def test_a_mark_fixed_on_screen_is_not_the_ball():
    noise = texture()
    ground = ball.Ground(2)
    rows = []
    for n in range(20):
        balls = [spot(0.9, 0.9, 0.9)]
        ground.compare(n, scene(25 * n, noise), [], balls, n == 0)
        rows.append(dict(balls=balls))
    assert ball.choose(rows, 2, "yolox") == [None] * 20


def test_a_faint_ball_counts_only_beside_a_clear_one():
    clear, faint = spot(0.5, 0.5, 0.4), spot(0.52, 0.5, 0.06, near=[0])
    assert picks([[clear], [faint], []]) == [0.5, 0.52, None]
    assert picks([[faint], [spot(0.5, 0.5, 0.4, near=[0])]]) == [0.52, 0.5]
    assert picks([[clear], [spot(0.9, 0.5, 0.06)]]) == [0.5, None]
    assert picks([[faint], [faint]]) == [None, None]


def test_checkpoints_from_before_the_ground_check_still_load():
    assert picks([[spot(0.5, 0.5, 0.4)], []]) == [0.5, None]


def test_close_ups_cover_the_lower_frame_in_frame_pixels():
    class Detector:
        seen = []

        def detect_balls(self, image):
            self.seen.append(image.shape[:2])
            ys, xs = np.nonzero(image[:, :, 0])
            if not len(xs):
                return np.zeros((0, 5), np.float32)
            return np.array([[xs[0], ys[0], xs[-1] + 1, ys[-1] + 1, 0.5]])

    image = np.zeros((1080, 1920, 3), np.uint8)
    image[900:910, 1890:1900] = 255
    found = ball.close_ups(image, Detector())
    assert found.tolist() == [[1890, 900, 1900, 910, 0.5]]
    assert Detector.seen == [(702, 702)] * 3
    assert ball.close_ups(np.zeros((1280, 720, 3), np.uint8), Detector()).shape == (0, 5)


def test_candidates_drop_repeats_and_oversized_boxes():
    boxes = np.array([[100, 100, 110, 110, 0.2], [102, 101, 112, 111, 0.6], [0, 0, 300, 300, 0.9]])
    assert [b["confidence"] for b in ball.candidates(boxes, 1920, 1080)] == [0.6]


def test_a_flat_pitch_marker_is_not_ball_shaped():
    boxes = np.array([[100, 100, 122, 110, 0.9], [300, 300, 315, 310, 0.2]])
    assert [b["confidence"] for b in ball.candidates(boxes, 1920, 1080)] == [0.2]
