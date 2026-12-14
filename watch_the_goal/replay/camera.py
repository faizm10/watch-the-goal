"""Experimental shot-local pan/zoom propagation. Failed links break the chain."""

import cv2
import numpy as np


def motion(previous, current, players):
    """Current normalized image to previous. Fit background, reject sparse support."""
    h, w = previous.shape
    mask = np.full_like(previous, 255)
    for p in players:
        x, y = round(p["u"] * w), round(p["v"] * h)
        cv2.rectangle(mask, (x - 10, y - 40), (x + 10, y + 3), 0, -1)
    corners = cv2.goodFeaturesToTrack(previous, 400, 0.015, 7, mask=mask)
    if corners is None or len(corners) < 20:
        return None
    tracked, status, error = cv2.calcOpticalFlowPyrLK(previous, current, corners, None)
    valid = (status.ravel() == 1) & (error.ravel() < 20)
    a, b = corners[valid].reshape(-1, 2), tracked[valid].reshape(-1, 2)
    if len(b) < 20:
        return None
    matrix, inliers = cv2.estimateAffinePartial2D(
        b, a, method=cv2.RANSAC, ransacReprojThreshold=2
    )
    if matrix is None or inliers.sum() < 16 or inliers.mean() < 0.6:
        return None
    support = b[inliers.ravel() == 1]
    if np.any(np.ptp(support, axis=0) < [w * 0.35, h * 0.15]):
        return None
    if (
        not 0.72 < np.linalg.det(matrix[:, :2]) < 1.35
        or np.linalg.norm(matrix[:, 2]) > 0.22 * w
    ):
        return None
    scale = np.diag([w, h, 1])
    return (np.linalg.inv(scale) @ np.vstack([matrix, [0, 0, 1]]) @ scale).tolist()


def mappings(frames, index, anchor, follow):
    """Yield (frame, transform to pitch) around the reviewed keyframe."""
    yield frames[index], anchor
    for step in (-1, 1):
        matrix = anchor
        for i in range(index + step, len(frames) if step > 0 else -1, step):
            if frames[i]["segment"] != frames[index]["segment"]:
                break
            if follow:
                link = frames[i if step > 0 else i + 1].get("to_previous")
                if link is None or abs(frames[i]["t"] - frames[index]["t"]) > 5:
                    break
                matrix = matrix @ (
                    np.asarray(link) if step > 0 else np.linalg.inv(link)
                )
            yield frames[i], matrix
