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
import threading
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
from PIL import Image

from . import director
from .recap import CAPTION_EASE, END_SECONDS, REEL_TITLE_SECONDS, TITLE_SECONDS, artwork, caption_window, kinetic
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
    caption: str = ""  # a lower third that slides in after the clip starts
    fade: float = 0.0  # seconds to fade in from and out to black
    plan: dict | None = None  # auto-director edit plan; None keeps today's pipeline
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
                    caption: Path | None = None, action_title: Path | None = None) -> list[str]:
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
        clock = ""
        position = f"(iw-ow)*{clip.crop:.4f}"
        if clip.crop_end is not None:
            clock = "setpts=PTS-STARTPTS,"
            u = f"min(1,max(0,t/{dur:.6f}))"
            pan = f"{clip.crop:.4f}+({clip.crop_end - clip.crop:.4f})*{u}*{u}*(3-2*{u})"
            position = f"'(iw-ow)*({pan})'"
        video = (f"[0:v]{clock}scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2,"
                 f"crop={w}:{h}:{position}:(ih-oh)/2,setsar=1,fps={OUTPUT_FPS},format=yuv420p[v]")
    edge = min(max(clip.fade, 0.05), dur / 3)
    audio_in = "0:a:0" if clip.has_audio else "1:a"
    audio = (
        f"[{audio_in}]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad,"
        f"atrim=0:{dur:.3f},afade=t=in:d={edge:.3f},afade=t=out:st={dur - max(edge, 0.12):.3f}:d={max(edge, 0.12):.3f}[a]"
    )
    cmd = [
        "ffmpeg", "-v", "error", "-y", "-nostdin",
        "-ss", f"{clip.start:.3f}", "-t", f"{dur:.3f}", "-i", clip.path,
    ]
    if not clip.has_audio:
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    index = 1 if clip.has_audio else 2
    video = video.replace("[v]", "[l0]")
    layer = 0
    if board:
        cmd += ["-i", str(board)]
        video += f";[l{layer}][{index}:v]overlay=0:0[l{layer + 1}]"
        index, layer = index + 1, layer + 1
    if action_title:
        cmd += ["-i", str(action_title)]
        video += f";[l{layer}][{index}:v]overlay=0:0:enable='lt(t,{REEL_TITLE_SECONDS})'[l{layer + 1}]"
        index, layer = index + 1, layer + 1
    if caption:
        a, b = caption_window(dur)
        e = CAPTION_EASE
        cmd += ["-loop", "1", "-framerate", str(OUTPUT_FPS), "-t", f"{dur:.3f}", "-i", str(caption)]
        slide = round(size[0] * 0.04)
        video += (f";[{index}:v]format=rgba,fade=t=in:st={a:.3f}:d={e}:alpha=1,"
                  f"fade=t=out:st={b:.3f}:d={e}:alpha=1[cap];"
                  f"[l{layer}][cap]overlay=x='-{slide}*max(0,1-max(0,t-{a:.3f})/{e})':y=0:eof_action=pass[l{layer + 1}]")
        index, layer = index + 1, layer + 1
    if clip.fade:
        video += f";[l{layer}]fade=t=in:d={edge:.3f},fade=t=out:st={dur - edge:.3f}:d={edge:.3f}[v]"
    else:
        video += f";[l{layer}]null[v]"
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


def shown_duration(clip: ExportClip) -> float:
    """Seconds this clip occupies in the reel. A plan stretches slow motion and freezes."""
    if not clip.plan:
        return clip.duration
    return director.output_duration({"start": clip.start, "end": clip.end, "plan": clip.plan})


def _even(n: float) -> int:
    n = int(max(2, round(n)))
    return n - (n % 2)


def _drain(pipe, bucket: list) -> None:
    bucket.append(pipe.read() if pipe is not None else b"")


def _fit_frame(frame: np.ndarray, scale: float, target: dict, size: tuple[int, int]) -> np.ndarray:
    """Zoom `frame` and fit it into `size` without leaving the source frame."""
    h, w = frame.shape[:2]
    ow, oh = size
    if scale <= 1.001 and w == ow and h == oh:
        return frame
    x, y, cw, ch = director.crop_window(w, h, target, scale)
    xi = min(w - 1, max(0, int(round(x))))
    yi = min(h - 1, max(0, int(round(y))))
    wi = min(w - xi, max(1, int(round(cw))))
    hi = min(h - yi, max(1, int(round(ch))))
    crop = frame[yi:yi + hi, xi:xi + wi]
    if crop.size == 0:
        crop = frame
    fit = min(ow / crop.shape[1], oh / crop.shape[0])
    nw = _even(crop.shape[1] * fit)
    nh = _even(crop.shape[0] * fit)
    nw, nh = min(nw, ow), min(nh, oh)
    resized = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_LINEAR)
    if nw == ow and nh == oh:
        return resized
    cover = max(ow / crop.shape[1], oh / crop.shape[0])
    bw, bh = max(2, int(crop.shape[1] * cover)), max(2, int(crop.shape[0] * cover))
    bg = cv2.resize(crop, (bw, bh), interpolation=cv2.INTER_LINEAR)
    bx = max(0, (bw - ow) // 2)
    by = max(0, (bh - oh) // 2)
    canvas = bg[by:by + oh, bx:bx + ow]
    if canvas.shape[0] != oh or canvas.shape[1] != ow:
        canvas = cv2.resize(bg, (ow, oh))
    canvas = (canvas.astype(np.float32) * 0.85).astype(np.uint8)
    y0 = (oh - nh) // 2
    x0 = (ow - nw) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = resized
    return canvas


def _overlay_rgba(base: np.ndarray, plate: np.ndarray, punch: float) -> np.ndarray:
    """Scale a full-frame RGBA title toward the centre and composite it."""
    punch = min(1.0, max(0.72, 0.72 + 0.28 * punch))
    ph, pw = plate.shape[:2]
    nw, nh = max(1, int(pw * punch)), max(1, int(ph * punch))
    resized = cv2.resize(plate, (nw, nh), interpolation=cv2.INTER_LINEAR)
    x0 = (pw - nw) // 2
    y0 = (ph - nh) // 2
    x1, y1 = min(pw, x0 + nw), min(ph, y0 + nh)
    patch = resized[: y1 - y0, : x1 - x0]
    if patch.size == 0:
        return base
    alpha = patch[:, :, 3:4].astype(np.float32) / 255.0
    if float(alpha.max()) <= 0:
        return base
    region = base[y0:y1, x0:x1].astype(np.float32)
    mixed = region * (1 - alpha) + patch[:, :, :3].astype(np.float32) * alpha
    out = base.copy()
    out[y0:y1, x0:x1] = mixed.astype(np.uint8)
    return out


def _soften(span: float) -> str:
    """A few milliseconds of fade so a speed change or a freeze does not click.

    Reversing the fade avoids needing the exact length after atempo.
    """
    fade = min(0.015, max(0.0, span) / 3)
    if fade < 0.004:
        return ""
    return f",areverse,afade=t=in:d={fade:.3f},areverse,afade=t=in:d={fade:.3f}"


def _write_audio(clip: ExportClip, segs: list[director.Segment], out_dur: float, dest: Path) -> None:
    """Stereo audio that follows the speed map. A freeze is silence. No source audio → silence."""
    if out_dur <= 0:
        raise ExportError("The edit plan produced an empty clip.")
    if not clip.has_audio:
        cmd = ["ffmpeg", "-v", "error", "-y", "-nostdin", "-f", "lavfi",
               "-t", f"{out_dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
               "-c:a", "pcm_s16le", str(dest)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise ExportError(friendly_error(proc.stderr, clip))
        return
    plays = [s for s in segs if s.kind == "play" and s.src_to - s.src_from >= 0.02]
    if not plays and not any(s.kind == "freeze" for s in segs):
        plays = [director.Segment("play", 0.0, clip.duration, 1.0, 0.0, clip.duration)]
    filters = []
    labels = []
    n_play = len(plays)
    if n_play == 1:
        filters.append("[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[s0]")
    elif n_play > 1:
        split = "".join(f"[s{i}]" for i in range(n_play))
        filters.append(
            f"[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asplit={n_play}{split}"
        )
    play_i = 0
    for seg in segs:
        label = f"p{len(labels)}"
        if seg.kind == "freeze":
            hold = max(0.0, seg.out_to - seg.out_from)
            if hold < 0.02:
                continue
            filters.append(f"anullsrc=r=48000:cl=stereo:d={hold:.3f}[{label}]")
        elif seg in plays:
            span = (seg.src_to - seg.src_from) / seg.rate if seg.rate else 0.0
            chain = (f"[s{play_i}]atrim=start={seg.src_from:.3f}:end={seg.src_to:.3f},asetpts=PTS-STARTPTS")
            if abs(seg.rate - 1.0) > 1e-3:
                chain += f",atempo={seg.rate:.4f}"
            chain += _soften(span)
            chain += f"[{label}]"
            filters.append(chain)
            play_i += 1
        else:
            continue
        labels.append(f"[{label}]")
    if not labels:
        raise ExportError("The edit plan produced no audio.")
    filters.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1,apad,atrim=0:{out_dur:.3f}[aout]")
    cmd = [
        "ffmpeg", "-v", "error", "-y", "-nostdin",
        "-ss", f"{clip.start:.3f}", "-t", f"{clip.duration:.3f}", "-i", clip.path,
        "-filter_complex", ";".join(filters), "-map", "[aout]",
        "-c:a", "pcm_s16le", str(dest),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise ExportError(friendly_error(proc.stderr, clip))


def render_directed(clip: ExportClip, out: Path, size: tuple[int, int], progress=None) -> float:
    """Decode the clip to raw frames, apply the plan, and encode one MP4.

    Frames are streamed. The returned file is upright, 30 fps, stereo AAC,
    at the source's display shape (the usual normalise step fits it to `size`
    afterwards). `size` is the reel shape, used for the title plate.
    """
    if shutil.which("ffmpeg") is None:
        raise ExportError("ffmpeg is not installed or not on PATH.")
    effects = (clip.plan or {}).get("effects") or []
    if not any(e.get("on", True) is not False for e in effects):
        raise ExportError("Nothing in the edit plan is on.")
    segs = director.timeline(clip.duration, effects)
    if not segs:
        raise ExportError("The edit plan produced an empty clip.")
    out_dur = segs[-1].out_to
    n_out = max(1, int(round(out_dur * OUTPUT_FPS)))
    # Cap the long side at 1920 so a 4K source is not decoded full size.
    long_side = max(clip.width, clip.height)
    scale = min(1.0, 1920 / long_side) if long_side else 1.0
    work_w, work_h = _even(clip.width * scale), _even(clip.height * scale)
    text = next((e for e in effects if e.get("type") == "text" and e.get("on", True) is not False and e.get("text")), None)
    plate = None
    if text:
        image = Image.open(BytesIO(kinetic(str(text["text"]), size, 1.0))).convert("RGBA")
        plate = cv2.resize(np.array(image), (work_w, work_h), interpolation=cv2.INTER_AREA)
    zoom = next((e for e in effects if e.get("type") == "zoom" and e.get("on", True) is not False), None)
    target = (zoom or {}).get("target") or {"x": 0.5, "y": 0.5}

    audio = out.with_suffix(".wav")
    _write_audio(clip, segs, n_out / OUTPUT_FPS, audio)
    decode = [
        "ffmpeg", "-v", "error", "-nostdin",
        "-ss", f"{clip.start:.3f}", "-t", f"{clip.duration:.3f}", "-i", clip.path, "-an",
        "-vf", f"fps={OUTPUT_FPS},scale={work_w}:{work_h}:flags=bilinear,format=rgb24",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    encode = [
        "ffmpeg", "-v", "error", "-y", "-nostdin",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{work_w}x{work_h}", "-r", str(OUTPUT_FPS),
        "-i", "pipe:0", "-i", str(audio),
        "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-ar", "48000",
        "-t", f"{n_out / OUTPUT_FPS:.3f}", "-movflags", "+faststart", str(out),
    ]
    dec = subprocess.Popen(decode, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    enc = subprocess.Popen(encode, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    dec_err: list = []
    enc_err: list = []
    threading.Thread(target=_drain, args=(dec.stderr, dec_err), daemon=True).start()
    threading.Thread(target=_drain, args=(enc.stderr, enc_err), daemon=True).start()
    nbytes = work_w * work_h * 3
    held = None
    held_i = -1
    try:
        assert dec.stdout is not None and enc.stdin is not None
        for out_i in range(n_out):
            out_t = out_i / OUTPUT_FPS
            src_t = director.source_at(segs, out_t)
            want = int(min(clip.duration - 1e-3, max(0.0, src_t)) * OUTPUT_FPS)
            while held_i < want:
                raw = dec.stdout.read(nbytes)
                if len(raw) < nbytes:
                    break
                held = np.frombuffer(raw, dtype=np.uint8).reshape(work_h, work_w, 3).copy()
                held_i += 1
            if held is None:
                raise ExportError(friendly_error((dec_err[0] if dec_err else b"").decode(errors="replace"), clip))
            amount = director.zoom_amount(out_t, src_t, zoom, segs) if zoom else 0.0
            scale = 1.0 + ((float(zoom.get("scale") or 1) - 1.0) * amount) if zoom else 1.0
            frame = _fit_frame(held, scale, target, (work_w, work_h))
            if text and plate is not None:
                start = director._out_at(segs, float(text.get("at") or 0))
                visible = float(text.get("at") or 0) <= src_t <= float(text.get("at") or 0) + float(text.get("dur") or 0)
                freeze = next((s for s in segs if s.kind == "freeze"), None)
                if freeze is not None and freeze.out_from <= out_t < freeze.out_to:
                    anchor = float(text.get("at") or 0)
                    if abs(anchor - freeze.src_from) < 0.2 or (float(text.get("at") or 0) <= freeze.src_from <= float(text.get("at") or 0) + float(text.get("dur") or 0)):
                        visible = True
                if visible:
                    punch = director.smoothstep(min(1.0, max(0.0, (out_t - start) / 0.3)))
                    frame = _overlay_rgba(frame, plate, punch)
            if progress and (out_i % 10 == 0 or out_i + 1 == n_out):
                progress(out_i / n_out)
            enc.stdin.write(np.ascontiguousarray(frame).tobytes())
        enc.stdin.close()
        dec.stdout.close()
        if dec.wait(timeout=60) != 0 and held is None:
            raise ExportError(friendly_error((dec_err[0] if dec_err else b"").decode(errors="replace"), clip))
        if enc.wait(timeout=120) != 0:
            raise ExportError(friendly_error((enc_err[0] if enc_err else b"").decode(errors="replace"), clip))
    finally:
        if enc.stdin and not enc.stdin.closed:
            enc.stdin.close()
        if dec.poll() is None:
            dec.kill()
        if enc.poll() is None:
            enc.kill()
        audio.unlink(missing_ok=True)
    return n_out / OUTPUT_FPS


def music_cue(path: str, cuts: list[float]) -> float:
    """Slip the music under fixed picture cuts if two clear bass onsets line up."""
    if len(cuts) < 2:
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
    seconds = np.r_[-np.inf, beats * hop / rate, np.inf]

    def score(offset):
        times = np.asarray(cuts) + offset
        right = np.searchsorted(seconds, times)
        errors = np.minimum(seconds[right] - times, times - seconds[right - 1])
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
    end: str = "",
    fade: float = 0.0,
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

    if music and not Path(music).is_file():
        raise ExportError("The music file moved. Choose it again in Reel details.")
    size = choose_layout(clips, layout)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".segments-", dir=work_dir or out_path.parent))
    total = sum(shown_duration(c) for c in clips)
    total += (TITLE_SECONDS if title else 0) + (END_SECONDS if end else 0)
    done = 0.0
    report = progress or (lambda fraction, message: None)
    try:
        segments = []

        def card(kind: str, text: str, seconds: float) -> Path:
            png = work / f"{kind}.png"
            png.write_bytes(artwork(kind, size, text))
            seg = work / f"{kind}.mp4"
            # Loop the still at the output frame rate, with the same stream layout as every segment.
            cmd = segment_command(ExportClip(str(png), 0, seconds, False, *size, fade=fade), seg, size)
            cmd[cmd.index("-ss"):cmd.index("-ss")] = ["-loop", "1", "-framerate", str(OUTPUT_FPS)]
            code, err = _run_with_progress(cmd, seconds, lambda _: None)
            if code:
                raise ExportError(friendly_error(err))
            return seg

        if title:
            report(0.0, "Rendering the opening title")
            segments.append(card("title", title, TITLE_SECONDS))
            done += TITLE_SECONDS
        overlay = None
        if action_title:
            overlay = work / "action-title.png"
            overlay.write_bytes(artwork("reel-title", size, action_title))
        cuts = []
        for i, clip in enumerate(clips):
            if i:
                cuts.append(done)
            seg = work / f"{i:03d}.mp4"
            label = clip.label or f"clip {i + 1}"
            report(done / total * 0.97, f"Rendering {label} ({i + 1}/{len(clips)})")

            def on_time(t: float, base=done, label=label, i=i) -> None:
                report((base + t) / total * 0.97, f"Rendering {label} ({i + 1}/{len(clips)})")

            board = caption = None
            use, span = clip, shown_duration(clip)
            planned = clip.plan and any(e.get("on", True) is not False for e in clip.plan.get("effects") or [])
            if planned:
                directed = work / f"{i:03d}-plan.mp4"
                try:
                    def on_plan(frac: float, base=done, label=label, shown=span, i=i) -> None:
                        report((base + frac * shown) / total * 0.97, f"Directing {label} ({i + 1}/{len(clips)})")

                    render_directed(clip, directed, size, progress=on_plan)
                    info = probe(directed)
                    # The plan is already in the picture. The usual pass fits it,
                    # keeps a portrait crop, and adds the recap overlays.
                    use = ExportClip(
                        str(directed), 0.0, info.duration, info.has_audio, info.width, info.height,
                        label=clip.label, crop=clip.crop, crop_end=clip.crop_end,
                        board=clip.board, caption=clip.caption, fade=clip.fade,
                    )
                    span = info.duration
                except Exception:
                    # A broken plan, a short read, or a filter ffmpeg rejected.
                    # The plain clip still exports.
                    report(done / total * 0.97, f"Rendering {label} without the edit plan")
                    use, span = clip, clip.duration
            if use.board:
                board = work / "scoreboard.png"
                board.write_bytes(artwork("board", size, use.board))
            if use.caption:
                caption = work / "caption.png"
                caption.write_bytes(artwork("caption", size, use.caption))
            cmd = segment_command(use, seg, size, board, caption, overlay if i == 0 else None)
            code, err = _run_with_progress(cmd, span, on_time)
            if code != 0:
                raise ExportError(friendly_error(err, use))
            segments.append(seg)
            done += span
        if end:
            report(done / total * 0.97, "Rendering the end card")
            segments.append(card("end", end, END_SECONDS))
            done += END_SECONDS

        report(0.98, "Joining clips")
        listing = work / "list.txt"
        listing.write_text("".join(f"file '{s.name}'\n" for s in segments))
        tmp_out = out_path.with_name(out_path.stem + ".part.mp4")
        cmd = ["ffmpeg", "-v", "error", "-y", "-nostdin", "-f", "concat", "-safe", "0",
               "-i", str(listing)]
        if music:
            report(0.99, "Mixing music under match audio")
            fade_start = max(0, done - 0.5)
            cue = music_cue(music, cuts)
            mix = ("[0:a]asplit[match][key];"
                   "[1:a:0]aresample=48000,aformat=channel_layouts=stereo,volume=0.24,"
                   f"afade=t=in:d=0.20,afade=t=out:st={fade_start:.3f}:d=0.5[bed];"
                   "[bed][key]sidechaincompress=threshold=0.035:ratio=7:attack=12:release=300[duck];"
                   "[match][duck]amix=inputs=2:duration=first:normalize=0,"
                   "alimiter=limit=0.85:level=0:latency=1[a]")
            cmd += ["-stream_loop", "-1", "-ss", f"{cue:.3f}", "-i", music, "-filter_complex", mix,
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                    "-t", f"{done:.3f}"]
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
