"""One local replay worker. Only immutable raw results and atomic manifests survive restart."""

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..media import probe

from ..vision import detectors, models
from . import analytics, extract, players, tracking


class Cancelled(Exception):
    pass


def window(start, seconds):
    if (
        type(start) != int
        or not 0 <= start <= 86400
        or type(seconds) != int
        or not 0 <= seconds <= 86400
    ):
        raise ValueError(
            "Use whole seconds up to 24 hours. Set length to zero for the rest of the recording."
        )


def validate(path):
    with path.open("rb") as f:
        if f.read(12)[4:8] != b"ftyp":
            raise ValueError("Upload an MP4 or MOV video.")
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-protocol_whitelist",
        "file",
        "-f",
        "mov",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,codec_name:format=duration",
        "-of",
        "json",
        str(path),
    ]
    try:
        result = json.loads(
            subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=15)
        )
        stream = result["streams"][0]
        duration = float(result["format"]["duration"])
        if (
            not 0 < duration <= 86400
            or stream["codec_name"] not in ("h264", "hevc", "mpeg4", "av1", "vp9")
            or not 0 < stream["width"] * stream["height"] <= 4096 * 2160
        ):
            raise ValueError
        return duration
    except (ValueError, KeyError, IndexError, OSError, subprocess.SubprocessError):
        raise ValueError(
            "Unreadable video. Try an H.264 MP4 up to 4K and check FFmpeg is installed."
        ) from None


class ReplayJobs:
    def __init__(self, workspace):
        self.root = Path(workspace) / "replays"
        self.root.mkdir(mode=0o700, exist_ok=True)
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="match-replay")
        self.jobs = {}
        self.cancelled = set()
        for file in sorted(
            self.root.glob("*/job.json"), key=lambda x: x.stat().st_mtime
        ):
            job = tracking.read(file)
            self.jobs[job["id"]] = job
            if job["status"] in ("queued", "running", "cancelling"):
                self.update(
                    job["id"],
                    status="interrupted",
                    message="Processing stopped. Resume from the last checkpoint.",
                )

    def close(self):
        with self.lock:
            self.cancelled.update(
                k for k, j in self.jobs.items() if j["status"] in ("queued", "running")
            )
        self.pool.shutdown(wait=True)

    def folder(self, key):
        if (
            not isinstance(key, str)
            or not re.fullmatch("[a-f0-9]{32}", key)
            or key not in self.jobs
        ):
            raise ValueError("Unknown replay.")
        return self.root / key

    def list(self):
        with self.lock:
            return [dict(j) for j in reversed(list(self.jobs.values()))]

    def update(self, key, **changes):
        with self.lock:
            job = {**self.jobs[key], **changes}
            tracking.write(self.folder(key) / "job.json", job)
            self.jobs[key] = job
            return job

    def enqueue(self, spec, folder=None):
        with self.lock:
            for j in self.jobs.values():
                if j["spec"] == spec and not self.lost_video(j):
                    if folder:
                        (folder / "source.mp4").unlink()
                        folder.rmdir()
                    return j
            if folder is None:
                folder = self.root / uuid.uuid4().hex
                folder.mkdir(mode=0o700)
            key = folder.name
            self.jobs[key] = dict(
                id=key, spec=spec, progress=0, revision=0, status="new"
            )
            return self.retry(key)

    def lost_video(self, job):
        """A finished video replay that can no longer show its video."""
        return (
            job["status"] == "ready"
            and "model" in job["spec"]
            and not (self.root / job["id"] / "preview.mp4").exists()
        )

    def sample(self, start, seconds):
        window(start, seconds)
        return self.enqueue(
            dict(start=start, seconds=seconds, title="Metrica Sports · Game 1")
        )

    def full(self, key, ocr=None):
        """Reuse the immutable upload. Never replace the reviewed short job."""
        source = self.folder(key) / "source.mp4"
        spec = self.jobs[key]["spec"]
        if not source.is_file() or "model" not in spec:
            raise ValueError("Select an uploaded video.")
        duration = validate(source)
        folder = self.root / uuid.uuid4().hex
        folder.mkdir(mode=0o700)
        try:
            os.link(source, folder / "source.mp4")
        except OSError:
            folder.rmdir()
            raise ValueError(
                "Could not reuse the video. Import the original file instead."
            ) from None
        return self.enqueue(
            self.video_spec(
                spec["title"], spec["model"], spec["sha256"], 0, 0, duration, ocr
            ),
            folder,
        )

    @staticmethod
    def video_spec(name, model, digest, start, seconds, duration, ocr):
        remaining = math.ceil(duration - start)
        seconds = min(seconds or remaining, remaining)
        if ocr is None:
            ocr = models.model_path("jersey-crnn").is_file()
        return dict(
            start=start,
            seconds=seconds,
            model=model,
            sha256=digest,
            title=Path(name).name[:100],
            fps=2 if seconds > 600 else extract.FPS,
            ocr=bool(ocr),
            tracking_version=3,
            full=start == 0 and seconds == remaining,
        )

    def upload(self, stream, length, name, model, start, seconds, ocr=None):
        window(start, seconds)
        if model not in detectors.NAMES or Path(name).suffix.lower() not in (
            ".mp4",
            ".mov",
            ".m4v",
        ):
            raise ValueError("Select a supported detector and an MP4 or MOV file.")
        if not 0 < length <= (shutil.disk_usage(self.root).free - (1 << 30)) // 2:
            raise ValueError(
                "Allow space for the upload, a preview copy and 1 GiB of workspace."
            )
        folder = self.root / uuid.uuid4().hex
        folder.mkdir(mode=0o700)
        source = folder / "source.mp4"
        digest = hashlib.sha256()
        try:
            with source.open("xb") as out:
                while length:
                    chunk = stream.read(min(1 << 20, length))
                    if not chunk:
                        raise ValueError("Upload interrupted.")
                    length -= len(chunk)
                    digest.update(chunk)
                    out.write(chunk)
            duration = validate(source)
            if start >= duration:
                raise ValueError("Start time exceeds video duration.")
        except Exception:
            source.unlink(missing_ok=True)
            folder.rmdir()
            raise
        return self.enqueue(
            self.video_spec(
                name, model, digest.hexdigest(), start, seconds, duration, ocr
            ),
            folder,
        )

    def retry(self, key):
        with self.lock:
            self.folder(key)
            if self.jobs[key]["status"] not in (
                "new",
                "failed",
                "interrupted",
                "cancelled",
            ):
                raise ValueError("This job cannot be retried.")
            self.cancelled.discard(key)
            job = self.update(key, status="queued", message="Queued")
            self.pool.submit(self.run, key)
            return job

    def cancel(self, key):
        with self.lock:
            self.folder(key)
            if self.jobs[key]["status"] not in ("running", "queued"):
                raise ValueError("This job is no longer processing.")
            self.cancelled.add(key)
            return self.update(
                key, status="cancelling", message="Stopping at next checkpoint"
            )

    def run(self, key):
        folder = self.folder(key)
        spec = self.jobs[key]["spec"]

        def progress(value, message):
            with self.lock:
                if key in self.cancelled:
                    raise Cancelled
                self.update(
                    key, status="running", progress=round(value, 3), message=message
                )

        try:
            progress(0.01, "Opening source")
            if "model" in spec:
                data = extract.extract(folder, spec, progress)
            else:
                files = tracking.sample_files(self.root, progress)
                progress(0.85, "Aligning team clocks")
                data = tracking.metrica(files, spec["start"], spec["seconds"])
            progress(0.96, "Building replay")
            tracking.write(folder / "tracks.json", data)
            with self.lock:
                progress(0.99, "Finishing")
                self.update(key, status="ready", progress=1, message="Ready")
        except Cancelled:
            self.update(
                key,
                status="cancelled",
                message="Cancelled. Saved checkpoints can be resumed.",
            )
        except Exception as exc:
            self.update(
                key, status="failed", message=str(exc)[:400] or type(exc).__name__
            )

    def result(self, key, edit=None, revision=None):
        with self.lock:
            folder = self.folder(key)
            job = self.jobs[key]
            if job["status"] != "ready":
                raise ValueError("Wait for processing to finish.")
            edits = job.get("edits", [])
            if edit is not None:
                if revision != job["revision"]:
                    raise ValueError("Replay changed. Reload before editing.")
                if edit != "undo":
                    if not isinstance(edit, dict) or len(edits) >= 1000:
                        raise ValueError("Invalid edit or correction limit reached.")
                    json.dumps(edit, allow_nan=False)
                    if edit.get("action") == "profile":
                        if edit.get("profile") is None:
                            edit = {**edit, "profile": uuid.uuid4().hex}
                        elif (
                            not isinstance(edit["profile"], str)
                            or edit["profile"] not in self.profiles()
                        ):
                            raise ValueError("Unknown profile.")
                edits = edits[:-1] if edit == "undo" else edits + [edit]
            data = analytics.analyse(tracking.read(folder / "tracks.json"), edits)
            if edit is not None:
                links = {
                    r["profile"]: dict(track=pid, **r)
                    for pid, r in data["roster"].items()
                    if r.get("profile")
                }
                job = self.update(
                    key, revision=revision + 1, edits=edits, profiles=links
                )
            data.update(revision=job["revision"], id=key)
            return data

    def profiles(self):
        catalog = {}
        for job in self.list():
            for key, details in job.get("profiles", {}).items():
                catalog.setdefault(key, details)
        return catalog

    def history(self, profile):
        if profile not in self.profiles():
            raise ValueError("Unknown player profile.")
        rows = []
        for job in self.list():
            if profile not in job.get("profiles", {}):
                continue
            data = self.result(job["id"])
            track = job["profiles"][profile]["track"]
            if data["roster"].get(track, {}).get("profile") == profile:
                rows.append(players.summary(data, track))
        return sorted(rows, key=lambda row: row["player"]["date"], reverse=True)

    def clip(self, key, start, end, target):
        folder = self.folder(key)
        if (
            self.jobs[key]["status"] != "ready"
            or not (folder / "preview.mp4").exists()
            or type(start) not in (int, float)
            or type(end) not in (int, float)
            or not 0 <= start < end
            or start >= (duration := probe(folder / "preview.mp4").duration)
            or end > duration + 0.5
        ):
            raise ValueError("Choose an interval inside a processed video.")
        try:
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-y",
                    "-ss",
                    str(start),
                    "-i",
                    str(folder / "preview.mp4"),
                    "-t",
                    str(end - start),
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-c:a",
                    "aac",
                    "-movflags",
                    "+faststart",
                    str(target),
                ],
                check=True,
                timeout=max(180, 2 * (end - start)),
                stderr=subprocess.DEVNULL,
            )
        except subprocess.SubprocessError:
            raise ValueError("Could not export that interval.") from None
