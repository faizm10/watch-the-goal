"""Follow a user-selected subject through a short, continuous shot.

A portrait crop has room for context only when the tracked features stay
together and a single eased pan can follow them. Otherwise keep the wide shot.
"""

from __future__ import annotations

import cv2
import numpy as np

from .frames import sample_frames

MAX_TRACK_SECONDS = 24


def pan_from_point(path: str, start: float, end: float, x: float, y: float) -> tuple[float, float] | None:
    duration = end - start
    if not 0 < duration <= MAX_TRACK_SECONDS or not (0 <= x <= 1 and 0 <= y <= 1):
        return None
    times = np.linspace(start, max(start, end - .05), max(4, round(duration * 10)))
    frames = iter(sample_frames(path, times, max_side=640))
    initial = next(frames, None)
    if initial is None:
        return None
    previous = cv2.cvtColor(initial[1], cv2.COLOR_BGR2GRAY)
    h, w = previous.shape
    crop_width = h * 9 / 16
    if w - crop_width < .05 * w:
        return None
    centre = np.array([x * w, y * h])
    mask = np.zeros_like(previous)
    cv2.circle(mask, tuple(np.rint(centre).astype(int)), round(.035 * w), 255, -1)
    points = cv2.goodFeaturesToTrack(previous, 36, .015, 3, mask=mask)
    if points is None or len(points) < 8:
        return None

    offsets = points[:, 0] - centre
    positions = [centre[0]]
    for _, frame in frames:
        current = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        updated, forward, _ = cv2.calcOpticalFlowPyrLK(previous, current, points, None)
        if updated is None or not np.isfinite(updated).all():
            return None
        reverse, backward, _ = cv2.calcOpticalFlowPyrLK(current, previous, updated, None)
        if reverse is None:
            return None
        good = (forward.ravel() == 1) & (backward.ravel() == 1)
        good &= np.linalg.norm((points - reverse)[:, 0], axis=1) < 1.3
        estimates = updated[good, 0] - offsets[good]
        if len(estimates) < 6:
            return None
        median = np.median(estimates, axis=0)
        agreed = np.linalg.norm(estimates - median, axis=1) < .024 * w
        if agreed.sum() < 6:
            return None
        points = updated[good][agreed]
        offsets = offsets[good][agreed]
        positions.append(float(np.median(estimates[agreed, 0])))
        previous = current

    if len(positions) != len(times):
        return None
    travel = w - crop_width
    left = np.clip(np.array([positions[0], positions[-1]]) - crop_width / 2, 0, travel)
    u = np.linspace(0, 1, len(positions))
    centres = left[0] + (left[1] - left[0]) * u * u * (3 - 2 * u) + crop_width / 2
    # Reserve most of the crop for surrounding play and reject abrupt camera
    # moves, occlusions and excursions that our simple two-point pan cannot fit.
    if np.max(np.abs(positions - centres)) > crop_width * .22:
        return None
    return tuple(round(float(v / travel), 4) for v in left)
