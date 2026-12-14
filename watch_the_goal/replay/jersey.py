"""Local jersey OCR. A reading is evidence, never a reviewed profile."""

import base64

import cv2 as cv
import numpy as np

from ..vision import models
from .tracking import read, write


def locate(im):
    """Find one or two aligned high-contrast components in the torso, in either polarity."""
    h, w = im.shape[:2]
    c = im[int(0.15 * h) : int(0.75 * h), int(0.25 * w) : int(0.75 * w)]
    red = c[:, :, 2].mean() > c[:, :, 0].mean() + 25
    g = im[:, :, 2] if red else cv.cvtColor(im, cv.COLOR_BGR2GRAY)
    g = cv.resize(g, (w * 3, h * 3), interpolation=cv.INTER_CUBIC)
    h, w = g.shape
    mid = g[int(0.15 * h) : int(0.75 * h), int(0.25 * w) : int(0.75 * w)]
    base = np.median(mid)
    high, low = np.percentile(mid, [97, 3])
    if max(high - base, base - low) < 47:
        return
    if base - low > high - base:
        g = 255 - g
        high, base = 255 - low, 255 - base
    mask = (g > base + 0.44 * (high - base)).astype(np.uint8)
    blobs = cv.connectedComponentsWithStats(mask)[2][1:]
    boxes = []
    for x, y, a, b, s in blobs:
        if (
            0.17 * h < b < 0.49 * h
            and 0.09 * b < a < 1.7 * b
            and 0.15 < s / (a * b) < 0.92
            and 0.2 * w < x + a / 2 < 0.8 * w
            and 0.23 * h < y + b / 2 < 0.73 * h
        ):
            boxes.append((x, y, a, b))
    if not boxes:
        return
    x, y, a, b = max(boxes, key=lambda q: q[3])
    pairs = [
        (u, v, i, j)
        for u, v, i, j in boxes
        if abs(y + b / 2 - v - j / 2) < 0.2 * b
        and j > 0.63 * b
        and u < x + a + 0.3 * b
        and x < u + i + 0.3 * b
    ]
    l, t, r, z = (
        min(u for u, v, i, j in pairs),
        min(v for u, v, i, j in pairs),
        max(u + i for u, v, i, j in pairs),
        max(v + j for u, v, i, j in pairs),
    )
    k = round(b * 0.12)
    return g[max(0, t - k) : z + k, max(0, l - k) : r + k]


def decode(logits):
    """Greedy CTC. Reject non-digits, low scoring symbols and implausible lengths."""
    values = logits.reshape(-1, 37)
    scores = np.exp(values - values.max(axis=1, keepdims=True))
    scores /= scores.sum(axis=1, keepdims=True)
    digits = []
    last = 0
    for row in scores:
        code = int(row.argmax())
        if code > 10:
            return None
        if code and code != last:
            digits.append((str(code - 1), float(row[code])))
        last = code
    if not 1 <= len(digits) <= 2:
        return None
    score = min(p for _, p in digits)
    if score < 0.85:
        return None
    return ["".join(k for k, _ in digits), round(score, 4)]


class Reader:
    def __init__(self):
        path = models.require(models.JERSEY.detector)
        if models.sha256_of(path) != models.JERSEY.sha256:
            raise ValueError("Jersey OCR checksum failed. Download jersey-crnn again.")
        self.net = cv.dnn.readNet(str(path))

    def predict(self, encoded):
        if not encoded:
            return None
        image = cv.imdecode(np.frombuffer(base64.b64decode(encoded), np.uint8), 1)
        patch = locate(image)
        if patch is None:
            return None
        blob = cv.dnn.blobFromImage(patch, 1 / 127.5, (100, 32), 127.5)
        self.net.setInput(blob)
        return decode(self.net.forward())

    def batch(self, folder, rows):
        if not rows:
            return
        cache = folder / "numbers"
        cache.mkdir(exist_ok=True)
        file = cache / f"{rows[0]['t']:.3f}.json"
        if file.exists():
            results = read(file)
        else:
            results = [
                [self.predict(p.get("shirt")) for p in row["players"]] for row in rows
            ]
            write(file, results)
        for row, values in zip(rows, results, strict=True):
            for p, value in zip(row["players"], values, strict=True):
                if not value:
                    continue
                if len(value[0]) == 1:
                    # CTC can collapse repeated digits (22 → 2). Abstain on wide crops.
                    patch = locate(
                        cv.imdecode(
                            np.frombuffer(base64.b64decode(p["shirt"]), np.uint8), 1
                        )
                    )
                    if patch is None or patch.shape[1] > 0.74 * patch.shape[0]:
                        continue
                p["reading"] = value
