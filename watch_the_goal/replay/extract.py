"""Replay video worker with resumable tracking and local identity evidence."""

import math
import subprocess
import time
from typing import Protocol

import cv2
import numpy as np

from ..vision import detectors, models
from ..media import probe
from . import checkpoints, identity, jersey
from .tracking import BALL

FPS = 5


class Detector(Protocol):
    def detect_objects(self, image: np.ndarray) -> tuple[np.ndarray, np.ndarray]: ...


def prepare(folder, spec, progress):
    video = folder / "preview.mp4"
    if video.exists():
        return video
    tmp = folder / "encoding.mp4"
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-protocol_whitelist",
        "file",
        "-f",
        "mov",
        "-ss",
        str(spec["start"]),
        "-i",
        str(folder / "source.mp4"),
        "-t",
        str(spec["seconds"]),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-vf",
        "fps=25,scale='trunc(min(1920,iw)/2)*2':-2,setsar=1",
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-c:a",
        "aac",
        "-map_metadata",
        "-1",
        "-movflags",
        "+faststart",
        str(tmp),
    ]
    source = probe(folder / "source.mp4")
    if (
        spec["start"] == 0
        and spec["seconds"] >= source.duration
        and source.browser_safe
        and source.audio_codec in (None, "aac")
        and not source.rotation
        and source.width <= 1920
    ):
        # Remux full H.264 recordings without losing fine detail on shirts.
        cmd[cmd.index("-vf") : cmd.index("-map_metadata")] = ["-c", "copy"]
    process = subprocess.Popen(cmd, stderr=subprocess.DEVNULL)
    try:
        while process.poll() is None:
            progress(0.03, "Preparing synchronized video")
            time.sleep(0.2)
        if process.returncode:
            raise ValueError("FFmpeg could not read this clip. Try an H.264 MP4.")
        tmp.replace(video)
        return video
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        tmp.unlink(missing_ok=True)


def propose(image):
    """Suggest corners only for an isolated, fully visible green quadrilateral."""
    hsv = cv2.cvtColor(cv2.resize(image, (480, 270)), cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (30, 35, 28), (95, 255, 255))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    hull = cv2.convexHull(max(contours, key=cv2.contourArea))
    quad = cv2.approxPolyDP(hull, 0.025 * cv2.arcLength(hull, True), True)
    if len(quad) != 4 or cv2.contourArea(quad) < 480 * 270 * 0.2:
        return None
    points = quad.reshape(4, 2) / [480, 270]
    if np.min(points) < 0.005 or np.max(points) > 0.995:
        return None
    top1, top2, low1, low2 = sorted(points.tolist(), key=lambda p: p[1])
    return sorted([top1, top2]) + sorted([low1, low2], reverse=True)


def observe(image, detector: Detector):
    h, w = image.shape[:2]
    people, balls = detector.detect_objects(image)
    players = []
    for x, y, r, b, c in people[:60].tolist():
        x, y, r, b = max(0, int(x)), max(0, int(y)), min(w, int(r)), min(h, int(b))
        if b - y < 9 or r - x < 4:
            continue
        crop = image[
            y + (b - y) // 5 : y + (b - y) // 2, x + (r - x) // 4 : r - (r - x) // 4
        ]
        kit = cv2.cvtColor(
            cv2.resize(crop, (1, 1), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2LAB
        )
        players.append(
            dict(
                u=(x + r) / 2 / w,
                v=b / h,
                confidence=round(c, 4),
                kit=kit.flatten().tolist(),
                box=[x / w, y / h, r / w, b / h],
            )
        )
    candidates = [
        dict(u=(x + r) / 2 / w, v=(y + b) / 2 / h, confidence=round(c, 4))
        for x, y, r, b, c in balls.tolist()
        if 0 < (r - x) / w < 0.06
        and 0 < (b - y) / h < 0.1
        and 0 <= x + r <= 2 * w
        and 0 <= y + b <= 2 * h
    ]
    return players, candidates


def observations(video, folder, detector, progress, fps=FPS, reader=None):
    rows = []
    for batch in checkpoints.batches(video, folder, detector, progress, fps):
        if reader:
            reader.batch(folder, batch)
        for row in batch:
            for p in row["players"]:
                p.pop("shirt", None)
        rows.extend(batch)
    return rows


class Tracker:
    """One-to-one short-range association with velocity, colour and a finite lost buffer."""

    def __init__(self):
        self.active = {}
        self.serial = 0
        self.anchors = {}
        self.last_read = {}

    def step(self, players, t, cut, transform=None):
        self.active = {
            i: a for i, a in self.active.items() if not cut and t - a[0] <= 0.61
        }
        links = []
        # Convert detections to the previous view for short-range matching.
        positions = []
        for q in players:
            u, v = q["u"], q["v"]
            if transform:
                u, v, _ = np.asarray(transform) @ [u, v, 1.0]
            positions.append((float(u), float(v)))
        for pid, (last, p, du, dv) in self.active.items():
            dt = t - last
            for j, q in enumerate(players):
                u, v = positions[j]
                d = math.hypot(p["u"] + dt * du - u, p["v"] + dt * dv - v)
                colour = math.dist(p["kit"], q["kit"])
                look = 0
                if "look" in p:
                    if (
                        math.dist(p["look"][4:6], q["look"][4:6]) > 26
                        or math.dist(self.anchors[pid], q["look"][4:6]) > 30
                    ):
                        continue
                    look = sum(abs(a - b) for a, b in zip(p["look"], q["look"])) / 27
                    h = p["box"][3] - p["box"][1]
                    k = q["box"][3] - q["box"][1]
                    if max(h, k) > 1.65 * min(h, k) or look > 28:
                        continue
                    if pid in self.last_read and q.get("reading"):
                        prev, digit = self.last_read[pid], q["reading"][0]
                        # A partly obscured two-digit shirt can lose one digit.
                        # Permit that only with strong spatial and clothing agreement.
                        # Occluded feet can jitter and make the velocity prediction
                        # worse than the previous camera-compensated location.
                        offset = math.hypot(p["u"] - u, p["v"] - v)
                        partial = (
                            (digit in prev or prev in digit)
                            and min(d, offset) < 0.025
                            and look < 15
                        )
                        if prev != digit and not partial:
                            continue
                cost = d + colour * 0.00035 + look * 0.002
                if d < 0.025 + 0.08 * dt and colour < 100 and cost < 0.06 + 0.07 * dt:
                    links.append((cost, pid, j))
        matches = {}
        used = set()
        for _, pid, j in sorted(links):
            if j not in matches and pid not in used:
                matches[j] = pid
                used.add(pid)
        points = {}
        for j, p in enumerate(players):
            pid = matches.get(j)
            du = dv = 0
            if pid is None:
                self.serial += 1
                pid = f"P{self.serial}"
                if "look" in p:
                    self.anchors[pid] = p["look"][4:6]
            else:
                last, q, _, _ = self.active[pid]
                du, dv = [
                    0.65 * (coord - q[k]) / (t - last)
                    for k, coord in zip(("u", "v"), positions[j])
                ]
            if p.get("reading") and len(p["reading"][0]) >= len(
                self.last_read.get(pid, "")
            ):
                self.last_read[pid] = p["reading"][0]
            self.active[pid] = (t, p, du, dv)
            points[pid] = {**p, "state": "observed"}
        return points


def assign(frames):
    kits = {}
    for f in frames:
        for pid, p in f["points"].items():
            if pid != BALL:
                kits.setdefault(pid, []).append(p.pop("kit"))
    roster = {BALL: dict(role=BALL, team=None)}
    if not kits:
        return roster
    colours = np.array([np.median(samples, axis=0) for samples in kits.values()])
    # Deterministic two-means. Abstain on low separation and ambiguous shirts.
    centres = np.percentile(colours, [10, 90], axis=0)
    for _ in range(10):
        distances = np.linalg.norm(colours[:, None] - centres, axis=2)
        labels = distances.argmin(axis=1)
        if len(set(labels)) < 2:
            break
        centres = np.array([colours[labels == i].mean(axis=0) for i in range(2)])
    for pid, d in zip(kits, distances):
        team = None
        if len(kits) >= 4 and math.dist(*centres) > 24 and abs(d[0] - d[1]) > 8:
            team = ("home", "away")[int(d.argmin())]
        outlier = len(kits) >= 8 and min(d) > 55
        roster[pid] = dict(
            role="player",
            team=None if outlier else team,
            assignment="inferred",
            kit_outlier=bool(outlier),
        )
    return roster


def extract(folder, spec, progress):
    name = spec["model"]
    checkpoint = models.require(name)
    if models.sha256_of(checkpoint) != models.MODELS[name].sha256:
        raise ValueError("Detector checksum failed. Download the model again.")
    video = prepare(folder, spec, progress)
    fps = spec.get("fps", FPS)
    reader = jersey.Reader() if spec.get("ocr") else None
    rows = observations(video, folder, detectors.load(name), progress, fps, reader)
    progress(0.84, "Following players across camera movement")
    tracker = Tracker()
    frames = []
    segment = 0
    proposals = {}
    last = None
    for row in rows:
        t = row["t"]
        if row["cut"]:
            segment += 1
            last = None
            if row["proposal"]:
                proposals[str(segment)] = row["proposal"]
        points = tracker.step(row["players"], t, row["cut"], row["to_previous"])
        for b in sorted(row["balls"], key=lambda p: -p["confidence"]):
            if (
                last
                and t - last[0] < 0.61
                and math.hypot(b["u"] - last[1], b["v"] - last[2])
                > 0.03 + 0.65 * (t - last[0])
            ):
                continue
            points[BALL] = dict(**b, state="observed")
            last = t, b["u"], b["v"]
            break
        frames.append(
            dict(
                t=t,
                segment=segment,
                points=points,
                mapped=False,
                to_previous=row.get("to_previous"),
            )
        )
    progress(0.89, "Checking jersey votes and reconnecting returning players")
    roster = assign(frames)
    summary = identity.reconnect(frames, roster, fps)
    progress(0.95, "Saving player tracks")
    return dict(
        version=1,
        fps=fps,
        roster=roster,
        frames=frames,
        directions={},
        proposals=proposals,
        source=dict(
            name=spec["title"],
            identity=summary,
            duration=probe(video).duration,
            ocr_weights=models.JERSEY.sha256 if reader else None,
            model=name,
            sha256=spec["sha256"],
            start=spec["start"],
            weights=models.MODELS[name].sha256,
            opencv=cv2.__version__,
            inference_ms=float(np.median([row["ms"] for row in rows])),
        ),
    )
