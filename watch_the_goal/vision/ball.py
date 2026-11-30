"""Follow the ball through a candidate window and tell whether it went into a marked goal.

The person detectors are COCO models, so the same network that finds players
also scores "sports ball" (see :mod:`watch_the_goal.vision.detectors`). In a
wide shot the ball is a few pixels across and the whole frame hides it, so it
is looked for only in a crop around the marked goal a moment's motion was in
(:func:`crop`), sampled densely. This module links those detections into
tracks, picks the one that is the ball in play (:func:`main_track`), and checks
one thing: did it go from outside the goal box to inside and stay there (or
vanish into the net)? That is the image a goal leaves on
a fixed camera. It measures; the scoring in :mod:`watch_the_goal.detect`
decides what it is worth.

Everything here is pure numpy on normalised coordinates, so it is tested with
made-up boxes and no model.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

BALL_FPS = 8.0  # frames per second sampled around a candidate for the ball
BALL_BEFORE = 2.5  # seconds before the anchor
BALL_AFTER = 1.5
CROP = 1.0  # the crop is the goal box widened by this share of its size on every side
MAX_BALL_SIDE = 0.08  # a box taller or wider than this share of the frame is not a ball
MAX_PER_FRAME = 3  # strongest ball detections kept per frame
MAX_SPEED = 0.6  # frame widths per second: a hard shot across a wide shot
LINK_SLACK = 0.02  # frame widths, for detector jitter
MAX_GAP = 1.2  # seconds a track may go unseen (behind a player, in the net) and still continue
MIN_TRACK = 3  # points; shorter tracks are noise
MIN_TRAVEL = 0.03  # frame widths a track must cover to count as a ball in play, not a mark on the post
OUTSIDE_MARGIN = 0.1  # a point counts as outside a goal only this share of its size away
SETTLE = 1.5  # seconds after entry in which most sightings must still be inside


@dataclass
class BallPoint:
    t: float
    x: float  # centre, share of frame width
    y: float  # centre, share of frame height
    score: float


@dataclass
class BallEvidence:
    """What the ball did in one candidate window."""

    into_goal_t: float | None = None  # first time it was seen inside the goal it went into
    into_goal_label: str = ""
    seen: int = 0  # frames with a ball
    frames: int = 0
    tracks: list[list[BallPoint]] = field(default_factory=list, repr=False)

    def to_dict(self) -> dict:
        return {
            "into_goal_t": self.into_goal_t,
            "into_goal_label": self.into_goal_label,
            "seen": self.seen,
            "frames": self.frames,
            "tracks": len(self.tracks),
        }


def crop(area: dict, width: int, height: int, k: float = CROP) -> tuple[int, int, int, int]:
    """Pixel rectangle (x0, y0, x1, y1) around a goal box, widened by ``k`` of its size."""
    x0 = max(0, int((area["x"] - k * area["w"]) * width))
    y0 = max(0, int((area["y"] - k * area["h"]) * height))
    x1 = min(width, int(round((area["x"] + (1 + k) * area["w"]) * width)))
    y1 = min(height, int(round((area["y"] + (1 + k) * area["h"]) * height)))
    return x0, y0, x1, y1


def points(t: float, boxes: np.ndarray, width: int, height: int) -> list[BallPoint]:
    """Plausible balls in one frame, strongest first, as normalised centres."""
    out = []
    for x0, y0, x1, y1, score in boxes:
        if (x1 - x0) > MAX_BALL_SIDE * width or (y1 - y0) > MAX_BALL_SIDE * height:
            continue  # a round head or a big sign, not a ball on the pitch
        out.append(BallPoint(t, float((x0 + x1) / 2 / width), float((y0 + y1) / 2 / height), float(score)))
    out.sort(key=lambda p: -p.score)
    return out[:MAX_PER_FRAME]


def link(frames: list[list[BallPoint]]) -> list[list[BallPoint]]:
    """Greedy nearest-neighbour tracks. ``frames`` is one list of points per sampled time, in order."""
    active: list[list[BallPoint]] = []
    done: list[list[BallPoint]] = []
    for pts in frames:
        if not pts:
            continue
        t = pts[0].t
        still = []
        for track in active:
            (done if t - track[-1].t > MAX_GAP else still).append(track)
        active = still
        taken: set[int] = set()
        # The strongest points claim their nearest track first.
        for p in pts:
            best, best_d = None, None
            for i, track in enumerate(active):
                if i in taken:
                    continue
                last = track[-1]
                d = float(np.hypot(p.x - last.x, p.y - last.y))
                if d <= MAX_SPEED * (p.t - last.t) + LINK_SLACK and (best_d is None or d < best_d):
                    best, best_d = i, d
            if best is None:
                active.append([p])
                taken.add(len(active) - 1)
            else:
                active[best].append(p)
                taken.add(best)
    return [tr for tr in done + active if len(tr) >= MIN_TRACK]


def inside(p: BallPoint, area: dict, margin: float = 0.0) -> bool:
    mx, my = margin * area["w"], margin * area["h"]
    return (area["x"] - mx <= p.x <= area["x"] + area["w"] + mx
            and area["y"] - my <= p.y <= area["y"] + area["h"] + my)


def entry_time(track: list[BallPoint], area: dict, sightings: list[BallPoint] | None = None) -> float | None:
    """When the ball in ``track`` went into ``area`` and stayed, or None.

    It must be seen clearly outside the box first (so a spare ball lying in the
    net all along is not a goal), then inside, and in the next :data:`SETTLE`
    seconds be seen inside at least as often as outside (so a cross that flies
    through the box is not one, but one stray detection outside doesn't undo a
    goal). Vanishing after the entry is fine: a ball in the net is often hidden.

    With ``sightings`` (every ball seen in the window, tracked or not), the goal
    box must also have been empty before the approach: a ball still in the net
    from the last goal, plus a stray detection outside, is not a new goal.
    """
    was_outside = None  # the latest point clearly outside, before an entry
    for i, p in enumerate(track):
        if not inside(p, area, OUTSIDE_MARGIN):
            was_outside = p
            continue
        if was_outside is None or not inside(p, area):
            continue
        if sightings and any(q.t < was_outside.t and inside(q, area) for q in sightings):
            was_outside = None
            continue
        later = [q for q in track[i + 1:] if q.t - p.t <= SETTLE]
        stayed = sum(inside(q, area, OUTSIDE_MARGIN) for q in later)
        if stayed >= len(later) - stayed:
            return p.t
        was_outside = None  # it came back out; wait for the next approach
    return None


def measure(frames: list[tuple[float, np.ndarray, int, int]], goal_areas: list[dict],
            area_labels: list[str] | None = None) -> BallEvidence:
    """Ball evidence for one window. ``frames`` holds ``(t, ball boxes, width, height)``."""
    area_labels = area_labels or [f"goal area {i + 1}" for i in range(len(goal_areas))]
    per_frame = [points(t, boxes, w, h) for t, boxes, w, h in sorted(frames, key=lambda f: f[0])]
    ev = BallEvidence(seen=sum(1 for pts in per_frame if pts), frames=len(per_frame))
    ev.tracks = link(per_frame)
    ball = main_track(ev.tracks)
    if ball is None:
        return ev
    seen = [p for pts in per_frame for p in pts]
    for area, label in zip(goal_areas, area_labels, strict=True):
        t = entry_time(ball, area, seen)
        if t is not None and (ev.into_goal_t is None or t < ev.into_goal_t):
            ev.into_goal_t, ev.into_goal_label = t, label
    return ev


def travel(track: list[BallPoint]) -> float:
    xs, ys = [p.x for p in track], [p.y for p in track]
    return float(np.hypot(max(xs) - min(xs), max(ys) - min(ys)))


def main_track(tracks: list[list[BallPoint]]) -> list[BallPoint] | None:
    """The ball in play: of the tracks that move (a mark on the post doesn't), the one
    the detector was surest of for longest. A white sock makes a weaker, shorter track."""
    moving = [tr for tr in tracks if travel(tr) >= MIN_TRAVEL]
    return max(moving, key=lambda tr: sum(p.score for p in tr), default=None)
