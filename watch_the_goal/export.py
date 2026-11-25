"""Render selected clips into one shareable MP4.

Each clip is cut and normalised on its own (rotation, size, frame rate, audio
format) so footage from different phones lines up, then the normalised pieces
are joined without a second re-encode.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from .recap import REEL_TITLE_SECONDS, TITLE_SECONDS, artwork
from .media import MediaError, probe

OUTPUT_FPS = 30
SIZES = {"landscape": (1920, 1080), "portrait": (1080, 1920), "square": (1080, 1080)}


@dataclass
class ExportClip:
    path: str
    start: float
    end: float
    has_audio: bool
    width: int
    height: int
    label: str = ""

    crop: float | None = None  # horizontal position, 0..1; None fits the full shot
    board: str = ""
    crop_end: float | None = None

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


class ExportError(Exception):
    pass


def choose_layout(clips: list[ExportClip], layout: str = "auto") -> tuple[int, int]:
    if layout in SIZES:
        return SIZES[layout]
    portrait = sum(c.duration for c in clips if c.height > c.width)
    landscape = sum(c.duration for c in clips if c.width >= c.height)
    return SIZES["portrait" if portrait > landscape else "landscape"]


def segment_command(clip: ExportClip, out: Path, size: tuple[int, int], board: Path | None = None,
                    action_title: Path | None = None) -> list[str]:
    w, h = size
    dur = clip.duration
    # ffmpeg applies the source's rotation metadata while decoding, so every
    # clip reaches the filters upright. Clips whose shape differs from the
    # reel are fitted over a blurred fill instead of black bars.
    video = (
        f"[0:v]split=2[bgsrc][fgsrc];"
        f"[bgsrc]scale={w // 4}:{h // 4}:force_original_aspect_ratio=increase,"
        f"crop={w // 4}:{h // 4},boxblur=8:2,eq=brightness=-0.06,scale={w}:{h}[bg];"
        f"[fgsrc]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps={OUTPUT_FPS},format=yuv420p[v]"
    )
    if h > w and clip.crop is not None:
        position = f"{clip.crop:.4f}"
        if clip.crop_end is not None:
            u = f"min(1,max(0,t/{dur:.6f}))"
            position += f"+({clip.crop_end - clip.crop:.4f})*{u}*{u}*(3-2*{u})"
        video = (f"[0:v]setpts=PTS-STARTPTS,scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2,"
                 f"crop={w}:{h}:'(iw-ow)*({position})':(ih-oh)/2,setsar=1,fps={OUTPUT_FPS},format=yuv420p[v]")
    fade_out = max(0.0, dur - 0.12)
    audio_in = "0:a:0" if clip.has_audio else "1:a"
    audio = (
        f"[{audio_in}]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad,"
        f"atrim=0:{dur:.3f},afade=t=in:d=0.05,afade=t=out:st={fade_out:.3f}:d=0.12[a]"
    )
    cmd = [
        "ffmpeg", "-v", "error", "-y", "-nostdin",
        "-ss", f"{clip.start:.3f}", "-t", f"{dur:.3f}", "-i", clip.path,
    ]
    if not clip.has_audio:
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    index = 1 if clip.has_audio else 2
    for image, name, enable in ((board, "board", ""),
                                (action_title, "title", f":enable='lt(t,{REEL_TITLE_SECONDS})'")):
        if image:
            cmd += ["-i", str(image)]
            video = video.replace("[v]", f"[{name}]") + f";[{name}][{index}:v]overlay=0:0{enable}[v]"
            index += 1
    cmd += [
        "-filter_complex", f"{video};{audio}",
        "-map", "[v]", "-map", "[a]", "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high",
        "-c:a", "aac", "-b:a", "160k", "-video_track_timescale", "30000",
        "-progress", "pipe:1", "-nostats",
        str(out),
    ]
    return cmd


def friendly_error(stderr: str, clip: ExportClip | None = None) -> str:
    text = stderr.strip()
    lower = text.lower()
    where = f" while rendering {clip.label or Path(clip.path).name}" if clip else ""
    if "no space left" in lower:
        return f"The disk is full{where}. Free some space and export again."
    if "permission denied" in lower:
        return f"Permission denied{where}. Check that the export folder is writable."
    if "no such file" in lower or "does not exist" in lower:
        return f"A source file is missing{where}. It may have been moved or deleted; re-import it."
    if "invalid data found" in lower or "moov atom not found" in lower:
        return f"The source video is damaged or incomplete{where}. Try re-copying it from the phone."
    last = text.splitlines()[-1] if text else "ffmpeg failed without a message"
    return f"Export failed{where}: {last}"


def _run_with_progress(cmd: list[str], duration: float, on_time: Callable[[float], None]) -> tuple[int, str]:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert proc.stdout is not None
    for line in proc.stdout:
        key, _, value = line.strip().partition("=")
        if key == "out_time_us" and value.isdigit():
            on_time(min(duration, int(value) / 1e6))
    _, err = proc.communicate()
    return proc.returncode, err


def music_cue(path: str, cuts: list[float]) -> float:
    """Slip the music under fixed picture cuts if two clear bass onsets line up."""
    if not cuts:
        return 0.0
    rate, hop = 4000, 80
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-stream_loop", "-1", "-i", path,
           "-t", f"{cuts[-1] + 1.5:.3f}", "-vn", "-af", "lowpass=f=180", "-ac", "1", "-ar", str(rate),
           "-f", "f32le", "-"]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode or not proc.stdout:
        raise ExportError("Could not read the music track. Choose a playable audio file.")
    audio = np.frombuffer(proc.stdout, dtype="<f4")
    energy = np.sqrt(np.mean(audio[:len(audio) // hop * hop].reshape(-1, hop) ** 2, axis=1))
    if len(energy) < 10:
        return 0.0
    rise = np.maximum(0, energy[3:] - energy[:-3])
    beats = np.flatnonzero((rise[1:-1] >= rise[:-2]) & (rise[1:-1] > rise[2:])
                           & (rise[1:-1] > max(.008, np.percentile(rise, 95)))) + 4
    if len(beats) < 2:
        return 0.0
    seconds = beats * hop / rate

    def score(offset):
        errors = np.min(np.abs(seconds[:, None] - (np.asarray(cuts) + offset)), axis=0)
        return int(np.sum(errors < .09)), -float(np.minimum(errors, .15).sum())

    choices = np.arange(0, 1.21, .02)
    best = max(choices, key=score)
    return float(best) if score(best)[0] >= 2 and score(best) > score(0.0) else 0.0


def export_reel(
    clips: list[ExportClip],
    out_path: Path,
    layout: str = "auto",
    work_dir: Path | None = None,
    progress: Callable[[float, str], None] | None = None,
    title: str = "",
    action_title: str = "",
    music: str = "",
) -> dict:
    if not clips:
        raise ExportError("Nothing to export yet. Keep at least one clip.")
    if shutil.which("ffmpeg") is None:
        raise ExportError("ffmpeg is not installed or not on PATH.")
    for clip in clips:
        if not os.path.exists(clip.path):
            raise ExportError(
                f"Source file is missing: {clip.path}. It may have been moved; re-import it."
            )
        if clip.duration <= 0.05:
            raise ExportError(f"{clip.label or 'A clip'} is empty. Widen its start and end.")

    size = choose_layout(clips, layout)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".segments-", dir=work_dir or out_path.parent))
    total = sum(c.duration for c in clips)
    total += TITLE_SECONDS if title else 0
    done = 0.0
    report = progress or (lambda fraction, message: None)
    try:
        segments = []
        if title:
            card = work / "title.png"
            card.write_bytes(artwork("title", size, title))
            intro = work / "title.mp4"
            # Loop the still at the output frame rate, with the same stream layout as every segment.
            card_clip = ExportClip(str(card), 0, TITLE_SECONDS, False, *size)
            cmd = segment_command(card_clip, intro, size)
            cmd[cmd.index("-ss"):cmd.index("-ss")] = ["-loop", "1", "-framerate", str(OUTPUT_FPS)]
            code, err = _run_with_progress(cmd, TITLE_SECONDS, lambda _: None)
            if code:
                raise ExportError(friendly_error(err))
            segments.append(intro)
            done += TITLE_SECONDS
        overlay = None
        if action_title:
            overlay = work / "action-title.png"
            overlay.write_bytes(artwork("reel-title", size, action_title))
        for i, clip in enumerate(clips):
            seg = work / f"{i:03d}.mp4"
            label = clip.label or f"clip {i + 1}"
            report(done / total * 0.97, f"Rendering {label} ({i + 1}/{len(clips)})")

            def on_time(t: float, base=done, label=label, i=i) -> None:
                report((base + t) / total * 0.97, f"Rendering {label} ({i + 1}/{len(clips)})")

            board = None
            if clip.board:
                board = work / "scoreboard.png"
                board.write_bytes(artwork("board", size, clip.board))
            code, err = _run_with_progress(segment_command(clip, seg, size, board, overlay if i == 0 else None), clip.duration, on_time)
            if code != 0:
                raise ExportError(friendly_error(err, clip))
            segments.append(seg)
            done += clip.duration

        report(0.98, "Joining clips")
        listing = work / "list.txt"
        listing.write_text("".join(f"file '{s.name}'\n" for s in segments))
        tmp_out = out_path.with_name(out_path.stem + ".part.mp4")
        cmd = ["ffmpeg", "-v", "error", "-y", "-nostdin", "-f", "concat", "-safe", "0",
               "-i", str(listing)]
        if music:
            if not Path(music).is_file():
                raise ExportError("The music file moved. Choose it again in Reel details.")
            report(0.99, "Mixing music under match audio")
            fade_start = max(0, total - 0.5)
            cuts = np.cumsum([c.duration for c in clips[:-1]]).tolist()
            cue = music_cue(music, cuts)
            mix = ("[0:a]asplit[match][key];"
                   "[1:a:0]aresample=48000,aformat=channel_layouts=stereo,volume=0.24,"
                   f"afade=t=in:d=0.20,afade=t=out:st={fade_start:.3f}:d=0.5[bed];"
                   "[bed][key]sidechaincompress=threshold=0.035:ratio=7:attack=12:release=300[duck];"
                   "[match][duck]amix=inputs=2:duration=first:normalize=0,"
                   "alimiter=limit=0.85:level=0:latency=1[a]")
            cmd += ["-stream_loop", "-1", "-ss", f"{cue:.3f}", "-i", music, "-filter_complex", mix,
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                    "-t", f"{total:.3f}"]
        else:
            cmd += ["-c", "copy"]
        proc = subprocess.run(cmd + ["-movflags", "+faststart", str(tmp_out)], capture_output=True, text=True)
        if proc.returncode != 0:
            tmp_out.unlink(missing_ok=True)
            raise ExportError(friendly_error(proc.stderr))
        tmp_out.replace(out_path)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    try:
        info = probe(out_path)
    except MediaError as exc:
        raise ExportError(f"The reel was written but cannot be read back: {exc}") from exc
    report(1.0, "Done")
    return {
        "path": str(out_path),
        "duration": info.duration,
        "width": info.width,
        "height": info.height,
        "fps": info.fps,
        "clips": len(clips),
        "expected_duration": round(total, 3),
    }
