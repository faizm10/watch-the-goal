"""Decode at tracking timestamps and atomically checkpoint small batches of observations."""

import base64
import math
import subprocess
import time

import cv2
import numpy as np

from ..media import probe
from .ball import Ground
from .camera import motion
from .tracking import read, write


def describe(image, person):
    h, w = image.shape[:2]
    x, y, r, b = [round(a * z) for a, z in zip(person["box"], (w, h, w, h))]
    crop = image[y:b, x:r]
    # Keep local colour distributions of shirt, shorts and socks separately.
    patch = cv2.resize(crop, (20, 48), interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(patch, cv2.COLOR_BGR2LAB)
    person["look"] = (
        np.concatenate(
            [
                np.percentile(lab[a:z, 4:16].reshape(-1, 3), [20, 50, 80], axis=0)
                for a, z in ((8, 20), (22, 30), (32, 44))
            ]
        )
        .astype("uint8")
        .ravel()
        .tolist()
    )
    if b - y >= 60 and r - x >= 16:
        shirt = crop[round((b - y) * 0.12) : round((b - y) * 0.55)]
        if shirt.shape[0] > 120:
            shirt = cv2.resize(
                shirt, (round(shirt.shape[1] * 120 / shirt.shape[0]), 120)
            )
        ok, buf = cv2.imencode(".jpg", shirt, [cv2.IMWRITE_JPEG_QUALITY, 96])
        if ok:
            person["shirt"] = base64.b64encode(buf).decode("ascii")


def batches(video, folder, detector, progress, fps):
    from .extract import observe, propose

    media = probe(video)
    width, height = media.width, media.height
    directory = folder / f"samples-{fps}hz"
    directory.mkdir(exist_ok=True)
    index = 0
    batch_size = fps * 10 if media.duration > 150 else fps
    previous = None
    last = []
    ground = Ground(fps)
    while (file := directory / f"{index:08}.json").exists():
        saved = read(file)
        yield saved["rows"]
        index += len(saved["rows"])
        if saved["done"]:
            return
        last = saved["rows"][-1]["players"]
    # Include one prior sample on resume for camera motion. Align the seek to
    # the original time grid and decode only a short preroll.
    start = max(0, index - fps) // fps
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-ss",
        str(start),
        "-i",
        str(video),
        "-an",
        "-vf",
        f"fps={fps}:round=up,scale={width}:{height}",
        "-pix_fmt",
        "bgr24",
        "-f",
        "rawvideo",
        "-",
    ]
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    rows = []
    try:
        count = math.ceil(media.duration * fps)
        for n in range(start * fps, count + fps * 2):
            buf = process.stdout.read(width * height * 3)
            if not buf:
                if process.wait() != 0 or not index or index < count - fps:
                    raise ValueError(
                        "Preview decode ended early. Check the source file."
                    )
                write(
                    directory / f"{index - len(rows):08}.json",
                    dict(rows=rows, done=True),
                )
                yield rows
                return
            if len(buf) != width * height * 3:
                raise ValueError("Incomplete video frame.")
            if n < index - 1:
                continue
            image = np.frombuffer(buf, np.uint8).reshape(height, width, 3)
            small = cv2.cvtColor(cv2.resize(image, (640, 360)), cv2.COLOR_BGR2GRAY)
            if n == index:
                progress(
                    0.08 + 0.74 * min(1, index / count),
                    f"Tracking · {index / fps:.1f}s / {media.duration:.1f}s",
                )
                cut = previous is None or cv2.absdiff(previous, small).mean() > 44
                link = None if cut else motion(previous, small, last)
                t0 = time.perf_counter()
                players, balls = observe(image, detector)
                ground.compare(index, image, players, balls, cut)
                ms = round(1000 * (time.perf_counter() - t0), 2)
                for p in players:
                    describe(image, p)
                rows.append(
                    dict(
                        t=index / fps,
                        cut=bool(cut),
                        to_previous=link,
                        players=players,
                        balls=balls,
                        proposal=propose(image) if cut else None,
                        ms=ms,
                    )
                )
                index += 1
                last = players
                if len(rows) == batch_size:
                    write(
                        directory / f"{index - len(rows):08}.json",
                        dict(rows=rows, done=False),
                    )
                    yield rows
                    rows = []
            previous = small
        raise ValueError("Preview duration disagrees with the decoded video.")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()
