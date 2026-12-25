"""Find the match ball in a wide recording.

A distant ball is a few pixels wide, so the detector also looks at close-ups.
That finds bags, markers and balls left beside the pitch too. Those stay put on
the ground while the match ball moves, so each candidate is compared with the
ones seen up to 12 seconds earlier, after undoing the camera's movement.
"""

import math

import cv2
import numpy as np

from ..vision.detectors import EMPTY

# Per detector: score that starts a ball, and score that may continue one.
SCORES = {"yolox": (0.15, 0.05), "rfdetr-nano": (0.6, 0.2)}
CLOSE_UP = 0.65  # height of the square close-ups along the bottom of the frame
MAX_WIDTH, MAX_HEIGHT = 0.045, 0.08  # a larger "ball" is something else
MAX_STRETCH = 1.8  # wider than this is a flat marker, not a ball
SAME_BALL = 12 / 1920  # two detections this close are one ball
SAME_PIXEL = 5 / 1920  # fixed on screen, such as a watermark
SAME_PLACE = 40 / 1920  # fixed on the ground, allowing for camera error
LOOK_BACK = 12  # seconds
STILL_MATCHES = 3
STILL_SECONDS = 5


def close_ups(image, detector):
    """Balls from square crops side by side along the bottom of the frame."""
    h, w = image.shape[:2]
    side = min(w, round(h * CLOSE_UP))
    columns = math.ceil(w / side)
    found = [EMPTY]
    for column in range(columns):
        x = round(column * (w - side) / max(1, columns - 1))
        y = h - min(h, side)
        boxes = np.array(detector.detect_balls(image[y:, x : x + side]))
        if len(boxes):
            found.append(boxes + [x, y, x, y, 0])
    return np.concatenate(found)


def candidates(boxes, w, h):
    """Ball-sized boxes as normalized centres, strongest first, without repeats."""
    out = []
    for x, y, r, b, score in sorted(boxes.tolist(), key=lambda box: -box[4]):
        if not (0 < (r - x) / w < MAX_WIDTH and 0 < (b - y) / h < MAX_HEIGHT):
            continue
        if r - x > MAX_STRETCH * (b - y):
            continue
        ball = dict(u=(x + r) / 2 / w, v=(y + b) / 2 / h, confidence=round(score, 4))
        if not (0 <= ball["u"] <= 1 and 0 <= ball["v"] <= 1):
            continue
        if all(apart(ball, other, w, h) > SAME_BALL for other in out):
            out.append(ball)
    return out


def apart(a, b, w, h):
    """Distance as a share of the frame width."""
    return math.hypot(a["u"] - b["u"], (a["v"] - b["v"]) * h / w)


class Ground:
    """Remember recent candidates and where the ground was in their frames."""

    def __init__(self, fps):
        self.fps = fps
        self.seen = {}
        self.orb = cv2.ORB_create(2000, fastThreshold=7)
        self.matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)

    def features(self, image, players):
        h, w = image.shape[:2]
        small = cv2.resize(image, (960, round(960 * h / w)))
        grey = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        mask = np.full_like(grey, 255)
        for p in players:
            x, y, r, b = [
                round(edge * size)
                for edge, size in zip(p["box"], [*grey.shape[::-1]] * 2)
            ]
            mask[y:b, x:r] = 0
        points, descriptors = self.orb.detectAndCompute(grey, mask)
        return np.float32([p.pt for p in points]) / 960, descriptors

    def link(self, now, before):
        """Transform from this frame to an earlier one, or None if unsure."""
        if now[1] is None or before[1] is None:
            return None
        pairs = self.matcher.match(now[1], before[1])
        if len(pairs) <= 20:
            return None
        a = now[0][[p.queryIdx for p in pairs]]
        b = before[0][[p.trainIdx for p in pairs]]
        # Work in 1920-wide pixels so the tolerance is the same for every video.
        matrix, inliers = cv2.findHomography(
            a * 1920, b * 1920, cv2.USAC_MAGSAC, 4, maxIters=2000
        )
        if matrix is None or inliers.sum() < 60 or inliers.mean() <= 0.2:
            return None
        return matrix

    def compare(self, index, image, players, balls, cut):
        """Note on each ball which earlier candidates it matches.

        ``still`` lists [samples back, candidate] at the same place, and
        ``near`` lists candidates in the previous sample it could have come from.
        """
        if cut:
            self.seen = {}
        for old in list(self.seen):
            if index - old > LOOK_BACK * self.fps:
                del self.seen[old]
        if not balls:
            return
        h, w = image.shape[:2]
        now = self.features(image, players)
        reach = 0.03 + 0.36 / self.fps
        backs = {1, *range(self.fps, LOOK_BACK * self.fps + 1, self.fps)}
        for back in sorted(backs):
            if index - back not in self.seen:
                continue
            features, earlier = self.seen[index - back]
            matrix = self.link(now, features)
            for ball in balls:
                moved = shift(matrix, ball, w, h)
                for i, other in enumerate(earlier):
                    offset = apart(moved, other, w, h) if moved else 1
                    # One sample apart, a slow ball also looks still.
                    if back >= self.fps and (
                        offset < SAME_PLACE or apart(ball, other, w, h) < SAME_PIXEL
                    ):
                        ball.setdefault("still", []).append([back, i])
                    if back == 1 and offset < reach:
                        ball.setdefault("near", []).append(i)
        self.seen[index] = now, [dict(u=b["u"], v=b["v"]) for b in balls]


def shift(matrix, ball, w, h):
    if matrix is None:
        return None
    x, y, z = matrix @ [ball["u"] * 1920, ball["v"] * 1920 * h / w, 1]
    return dict(u=x / z / 1920, v=y / z / 1920 * w / h) if z else None


def choose(rows, fps, model):
    """The match ball in each row, or None."""
    start, carry_on = SCORES[model]
    # A match counts for both samples, so later sightings are used too.
    matches = [[set() for _ in row["balls"]] for row in rows]
    for n, row in enumerate(rows):
        for i, ball in enumerate(row["balls"]):
            for back, other in ball.get("still", []):
                matches[n][i].add(-back)
                matches[n - back][other].add(back)
    moving = []
    for row, found in zip(rows, matches):
        keep = []
        for i, times in enumerate(found):
            span = (max(times) - min(times)) / fps if times else 0
            if len(times) < STILL_MATCHES or span < STILL_SECONDS:
                keep.append(i)
        moving.append(keep)

    def best(n, allowed, score):
        options = [i for i in allowed if rows[n]["balls"][i]["confidence"] >= score]
        return max(
            options, key=lambda i: rows[n]["balls"][i]["confidence"], default=None
        )

    picks = [best(n, moving[n], start) for n in range(len(rows))]
    # A faint ball counts only beside a clear one, for up to three samples.
    for _ in range(3):
        before = list(picks)
        for n in range(len(rows)):
            if before[n] is not None:
                continue
            allowed = []
            for i in moving[n]:
                came_from = rows[n]["balls"][i].get("near", [])
                if n and before[n - 1] in came_from:
                    allowed.append(i)
                elif n + 1 < len(rows) and before[n + 1] is not None:
                    following = rows[n + 1]["balls"][before[n + 1]]
                    if i in following.get("near", []):
                        allowed.append(i)
            picks[n] = best(n, allowed, carry_on)
    return [
        None if i is None else {k: row["balls"][i][k] for k in ("u", "v", "confidence")}
        for row, i in zip(rows, picks)
    ]
