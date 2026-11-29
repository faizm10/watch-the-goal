"""Turn a clip's existing evidence into an editable edit plan.

Pure functions: no files, no ffmpeg. The export renderer and the preview
read the plan this module builds. A plan never invents a confidence score.
Each effect carries a plain-language reason.

Styles live in :data:`STYLES`. ``none`` is not a style here; it means the
caller should ignore the plan and leave the picture alone.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .detect import area_label
from .writer import CAPTION_LIMIT, clock, match_minute

# Seconds. Slow motion below this frame rate is capped so 30 fps footage
# does not stutter through a long 0.5× stretch.
FPS_FOR_FULL_SLOW = 50
SLOW_CAP = 1.0
MAX_ZOOM = 1.6
MIN_ZOOM = 1.0
MIN_RATE = 0.5  # ffmpeg atempo will not go slower, and neither do we

TAG_WORD = {
    "goal": "GOAL",
    "save": "SAVE",
    "near_miss": "NEAR MISS",
    "chance": "CHANCE",
    "tackle": "TACKLE",
}

# Timings and scales for one style. Adding a style is a new entry.
STYLES: dict[str, dict] = {
    "cinematic": {
        "slow_before": 1.5,
        "slow_after": 0.5,
        "slow_rate": 0.5,
        "freeze": 0.8,
        "zoom_scale": 1.35,
        "zoom_in": 0.4,
        "zoom_out": 0.5,
        "text_dur": 1.6,
        "text_anim": "punch",
    },
    "hype": {
        "slow_before": 1.5,
        "slow_after": 0.5,
        "slow_rate": 0.5,
        "freeze": 0.5,
        "zoom_scale": 1.55,
        "zoom_in": 0.35,
        "zoom_out": 0.35,
        "text_dur": 1.2,
        "text_anim": "punch",
    },
}
STYLE_NAMES = ("none", *STYLES)


@dataclass(frozen=True)
class Segment:
    """One piece of the rendered clock.

    ``play`` consumes source time ``src_from``→``src_to`` at ``rate``
    (1.0 is unchanged, 0.5 takes twice as long). ``freeze`` holds
    ``src_from`` and adds output time.
    """

    kind: str
    src_from: float
    src_to: float
    rate: float
    out_from: float
    out_to: float


def smoothstep(t: float) -> float:
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    return t * t * (3 - 2 * t)


def _rate(value) -> float:
    try:
        rate = float(value)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(rate) or rate <= 0:
        return 1.0
    return min(1.0, max(MIN_RATE, rate))


def has_user_edits(clip: dict) -> bool:
    return any(e.get("edited") for e in (clip.get("plan") or {}).get("effects") or [])


def _on(effects: list[dict], kind: str) -> list[dict]:
    return [e for e in effects if e.get("type") == kind and e.get("on", True) is not False]


def timeline(duration: float, effects: list[dict] | None) -> list[Segment]:
    """Source time → output time. The last segment's ``out_to`` is the
    rendered length. Freezes insert a hold at their ``at`` time."""
    duration = max(0.0, float(duration))
    if duration <= 0:
        return []
    effects = effects or []
    speeds = _on(effects, "speed")
    freeze = next(iter(_on(effects, "freeze")), None)
    freeze_at = None
    if freeze is not None:
        try:
            freeze_at = min(duration, max(0.0, float(freeze.get("at") or 0)))
            hold = max(0.0, float(freeze.get("hold") or 0))
        except (TypeError, ValueError):
            freeze_at, hold = None, 0.0
        if hold <= 0:
            freeze_at = None
    else:
        hold = 0.0
    cuts = {0.0, duration}
    for e in speeds:
        try:
            a = min(duration, max(0.0, float(e.get("from") or 0)))
            b = min(duration, max(0.0, float(e.get("to") or 0)))
        except (TypeError, ValueError):
            continue
        if b > a:
            cuts.add(a)
            cuts.add(b)
    if freeze_at is not None:
        cuts.add(freeze_at)
    pts = sorted(cuts)
    segs: list[Segment] = []
    out = 0.0

    def play(a: float, b: float) -> None:
        nonlocal out
        if b - a < 1e-4:
            return
        mid = (a + b) / 2
        rate = 1.0
        for e in speeds:
            try:
                fa, fb = float(e.get("from") or 0), float(e.get("to") or 0)
            except (TypeError, ValueError):
                continue
            if fa <= mid < fb or (abs(mid - duration) < 1e-6 and fa <= mid <= fb):
                rate = _rate(e.get("rate"))
        span = (b - a) / rate
        segs.append(Segment("play", a, b, rate, out, out + span))
        out += span

    def hold_frame(at: float) -> None:
        nonlocal out, freeze_at
        if freeze_at is None or abs(at - freeze_at) > 1e-4:
            return
        segs.append(Segment("freeze", freeze_at, freeze_at, 1.0, out, out + hold))
        out += hold
        freeze_at = None

    hold_frame(0.0)
    for a, b in zip(pts, pts[1:]):
        play(a, b)
        hold_frame(b)
    return segs


def output_duration(clip: dict) -> float:
    """Rendered seconds for one clip, including slow motion and freezes.

    Zoom and text do not change the length. With no plan, this is the
    source window.
    """
    base = max(0.0, float(clip["end"]) - float(clip["start"]))
    segs = timeline(base, (clip.get("plan") or {}).get("effects"))
    return segs[-1].out_to if segs else base


def played_length(clip: dict, style: str | None) -> float:
    """Length the reel meter should count. Style ``none`` ignores the plan."""
    base = max(0.0, float(clip["end"]) - float(clip["start"]))
    if style in (None, "", "none"):
        return base
    return output_duration(clip)


def crop_window(width: float, height: float, target: dict, scale: float) -> tuple[float, float, float, float]:
    """A zoom rectangle that stays inside the frame. ``target`` is 0–1."""
    width, height = float(width), float(height)
    if width <= 0 or height <= 0:
        return 0.0, 0.0, max(width, 0.0), max(height, 0.0)
    try:
        scale = float(scale)
    except (TypeError, ValueError):
        scale = 1.0
    if not math.isfinite(scale):
        scale = 1.0
    scale = min(MAX_ZOOM, max(MIN_ZOOM, scale))
    try:
        tx = float(target.get("x", 0.5))
        ty = float(target.get("y", 0.5))
    except (TypeError, ValueError, AttributeError):
        tx, ty = 0.5, 0.5
    if not math.isfinite(tx):
        tx = 0.5
    if not math.isfinite(ty):
        ty = 0.5
    tx, ty = min(1.0, max(0.0, tx)), min(1.0, max(0.0, ty))
    cw, ch = width / scale, height / scale
    x = min(max(0.0, tx * width - cw / 2), width - cw)
    y = min(max(0.0, ty * height - ch / 2), height - ch)
    return x, y, cw, ch


def zoom_amount(out_t: float, src_t: float, zoom: dict, segs: list[Segment]) -> float:
    """0 at rest, 1 at full punch. Eases in before the anchor and out after the freeze."""
    try:
        anchor = float(zoom.get("at") or 0)
        inn = max(1e-3, float(zoom.get("in_dur") or 0.4))
        out = max(1e-3, float(zoom.get("out_dur") or 0.4))
    except (TypeError, ValueError):
        return 0.0
    freeze = next((s for s in segs if s.kind == "freeze"), None)
    if freeze is not None and freeze.out_from - 1e-4 <= out_t < freeze.out_to:
        return 1.0
    if src_t < anchor:
        if src_t <= anchor - inn:
            return 0.0
        return smoothstep((src_t - (anchor - inn)) / inn)
    start = freeze.out_to if freeze is not None else _out_at(segs, anchor)
    if out_t <= start:
        return 1.0
    if out_t >= start + out:
        return 0.0
    return 1.0 - smoothstep((out_t - start) / out)


def _out_at(segs: list[Segment], src_t: float) -> float:
    """Output time at which source playback reaches ``src_t``, before a freeze at that instant."""
    for seg in segs:
        if seg.kind != "play":
            continue
        if seg.src_from - 1e-6 <= src_t <= seg.src_to + 1e-6:
            span = seg.src_to - seg.src_from
            frac = 0.0 if span <= 0 else (src_t - seg.src_from) / span
            return seg.out_from + frac * (seg.out_to - seg.out_from)
    return segs[-1].out_to if segs else 0.0


def source_at(segs: list[Segment], out_t: float) -> float:
    """Source time (seconds from the clip start) shown at an output time."""
    if not segs:
        return 0.0
    for seg in segs:
        last = seg is segs[-1]
        if seg.out_from - 1e-6 <= out_t < seg.out_to or (last and out_t >= seg.out_from):
            if seg.kind == "freeze":
                return seg.src_from
            span = seg.out_to - seg.out_from
            frac = 0.0 if span <= 0 else min(1.0, max(0.0, (out_t - seg.out_from) / span))
            return seg.src_from + frac * (seg.src_to - seg.src_from)
    return segs[-1].src_to


def _effect(kind: str, reason: str, **params) -> dict:
    return {"id": f"fx_{kind}", "type": kind, "reason": reason, "edited": False, "on": False, **params}


def _finish(clip: dict) -> float | None:
    """Anchor, in seconds from the clip start. None when the clip has no finish."""
    anchor = clip.get("anchor")
    if anchor is None:
        return None
    try:
        anchor = float(anchor)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(anchor):
        return None
    start = float(clip["start"])
    duration = max(0.0, float(clip["end"]) - start)
    rel = anchor - start
    if duration <= 0:
        return None
    return min(max(rel, 0.0), duration)


def _tag(clip: dict, source: dict) -> str | None:
    for call in source.get("calls") or []:
        if call.get("clip_id") == clip.get("id") and call.get("label") in TAG_WORD:
            return call["label"]
    return None


def _line(label: str, source: dict, when: float) -> str:
    text = TAG_WORD[label]
    minute = match_minute(source, when)
    if minute:
        text = f"{text} · {minute}'"
    return text[:CAPTION_LIMIT]


def _zoom_target(clip: dict, source: dict) -> tuple[dict, str]:
    """Goal box named in the clip's reasons, else the only box, else the centre.

    The director does not read motion. Detection already wrote which goal it saw.
    """
    areas = list(source.get("goal_areas") or [])
    reasons = " ".join(clip.get("reasons") or []).lower()
    named = []
    for i, area in enumerate(areas):
        label = area_label(area, i)
        if label.lower() in reasons:
            named.append((area, label))
    chosen = named[0] if named else (areas[0], area_label(areas[0], 0)) if len(areas) == 1 else None
    if chosen is None:
        return {"x": 0.5, "y": 0.5}, "centre of the frame"
    area, label = chosen
    try:
        x = float(area["x"]) + float(area["w"]) / 2
        y = float(area["y"]) + float(area["h"]) / 2
    except (KeyError, TypeError, ValueError):
        return {"x": 0.5, "y": 0.5}, "centre of the frame"
    return {"x": round(min(1.0, max(0.0, x)), 4), "y": round(min(1.0, max(0.0, y)), 4)}, label


def _slow_window(rel: float, duration: float, fps: float, preset: dict) -> tuple[float, float] | None:
    before, after = float(preset["slow_before"]), float(preset["slow_after"])
    if fps < FPS_FOR_FULL_SLOW and before + after > SLOW_CAP:
        after = min(after, SLOW_CAP)
        before = max(0.0, SLOW_CAP - after)
    start = max(0.0, rel - before)
    end = min(duration, rel + after)
    if end - start < 0.2:
        return None
    return round(start, 3), round(end, 3)


def _generate(clip: dict, source: dict, preset: dict) -> list[dict]:
    start = float(clip["start"])
    duration = max(0.0, float(clip["end"]) - start)
    rel = _finish(clip)
    info = source.get("info") or {}
    try:
        fps = float(info.get("fps") or 30)
    except (TypeError, ValueError):
        fps = 30.0
    if not math.isfinite(fps) or fps <= 0:
        fps = 30.0
    effects: list[dict] = []
    when = start + rel if rel is not None else (start + float(clip["end"])) / 2
    stamp = clock(when)
    if rel is not None:
        window = _slow_window(rel, duration, fps, preset)
        if window is not None:
            a, b = window
            effects.append(_effect(
                "speed", f"slow-mo on the finish at {stamp}",
                **{"from": a, "to": b, "rate": preset["slow_rate"]},
            ))
        effects.append(_effect(
            "freeze", f"freeze frame on the finish at {stamp}",
            at=round(rel, 3), hold=preset["freeze"],
        ))
        target, where = _zoom_target(clip, source)
        effects.append(_effect(
            "zoom", f"zoom in on the {where} at {stamp}",
            at=round(rel, 3), in_dur=preset["zoom_in"], hold=preset["freeze"],
            out_dur=preset["zoom_out"], scale=min(MAX_ZOOM, max(MIN_ZOOM, preset["zoom_scale"])),
            target=target, ease="smooth",
        ))
    label = _tag(clip, source)
    if label:
        text = _line(label, source, when)
        at = round(rel, 3) if rel is not None else round(min(0.4, duration * 0.5), 3)
        effects.append(_effect(
            "text", f"title “{text}” from your {label.replace('_', ' ')} tag",
            at=at, dur=preset["text_dur"], text=text, anim=preset["text_anim"],
        ))
    return effects


def follow_trim(clip: dict, source: dict, style: str, old_start: float) -> None:
    """Move the hold onto the finish inside the new trim, and remember it on the clip.

    Effects the user has not edited are built again, so the freeze stays on the
    same frame of the source. An effect they edited keeps its own timing, shifted
    so it still lands on that same frame, and is clamped inside the new clip.
    """
    new_start = float(clip["start"])
    duration = max(0.0, float(clip["end"]) - new_start)
    if style in STYLES:
        clip["plan"] = build_plan(clip, source, style)
    plan = clip.get("plan")
    if not isinstance(plan, dict):
        return
    shift = float(old_start) - new_start
    for effect in plan.get("effects") or []:
        if not effect.get("edited"):
            continue
        for key in ("at", "from", "to"):
            if isinstance(effect.get(key), (int, float)):
                effect[key] = round(min(duration, max(0.0, float(effect[key]) + shift)), 3)
        if isinstance(effect.get("from"), (int, float)) and isinstance(effect.get("to"), (int, float)):
            if effect["to"] < effect["from"]:
                effect["from"], effect["to"] = effect["to"], effect["from"]


def build_plan(clip: dict, source: dict, style: str, existing: dict | None = None) -> dict | None:
    """An edit plan for ``style``. Effects the user has edited are copied back unchanged.

    ``existing`` defaults to ``clip["plan"]``. Style ``none`` (or any unknown
    name) returns None: there is nothing to direct.
    """
    if style not in STYLES:
        return None
    previous = existing if existing is not None else (clip.get("plan") or {})
    kept: dict[str, dict] = {}
    for effect in previous.get("effects") or []:
        if effect.get("edited") and effect.get("type"):
            kept[effect["type"]] = dict(effect)
    fresh = {e["type"]: e for e in _generate(clip, source, STYLES[style])}
    effects = []
    for kind in ("speed", "freeze", "zoom", "text"):
        if kind in kept:
            effects.append(kept[kind])
        elif kind in fresh:
            effects.append(fresh[kind])
    return {
        "style": style,
        "effects": effects,
        "edited_effects": [e["id"] for e in effects if e.get("edited")],
    }
