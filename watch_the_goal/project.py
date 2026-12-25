"""Project state: imported sources, clips and reel order, saved as JSON.

A project lives in a workspace folder:

    <workspace>/project.json   state
    <workspace>/media/         copies of files dropped into the browser
    <workspace>/cache/         preview proxies
    <workspace>/exports/       rendered reels

Files imported by path are referenced in place and only ever read.
"""

from __future__ import annotations

from collections import deque
import copy
import hashlib
import json
import math
import threading
import time
import uuid
from pathlib import Path

from . import director, story
from .detect import (
    POST_ROLL, PRE_ROLL, STRONG_MAX_CLIP, Moment, clamp_window, fit_window, kinds_from_reasons,
    merge_overlapping, suggestion_tags,
)
from .media import MediaInfo
from .recap import END_SECONDS
from .review import DEFAULTS as REVIEW_DEFAULTS

LONG_RECORDING_SECONDS = 120.0
MIN_CLIP_SECONDS = 1.0
TARGET_MIN, TARGET_MAX = 30.0, 60.0
STATUSES = ("candidate", "kept", "skipped")
CALL_LABELS = ("goal", "save", "near_miss", "chance", "tackle", "other")  # see coach.py
# A walkthrough identification. The call labels also become calls, so re-tune
# can learn from them. Shot, buildup, foul and assist are notes for a later pass.
FEEDBACK_LABELS = ("goal", "save", "shot", "chance", "buildup", "foul", "assist", "tackle", "other")
FEEDBACK_TEXT = {
    "goal": "goal", "save": "save", "shot": "shot", "chance": "chance", "buildup": "buildup",
    "foul": "foul", "assist": "assist", "tackle": "tackle", "other": "not a highlight",
}
MIN_PLAY_SECONDS = 60.0  # a trimmed match shorter than this is a mistake, not a match
AUTO_OVERSHOOT = 1.25  # an auto-filled reel may run this far past its target rather than stop short
SAME_CALL_SECONDS = 3.0  # a second call this close to one with no clip replaces it


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _clock(t: float) -> str:
    t = max(0, int(round(float(t))))
    return f"{t // 60}:{t % 60:02d}"


class ProjectError(Exception):
    pass


class Project:
    def __init__(self, workspace: Path):
        self.workspace = Path(workspace).expanduser().resolve()
        self.lock = threading.RLock()
        for sub in ("media", "cache", "exports"):
            (self.workspace / sub).mkdir(parents=True, exist_ok=True)
        self.file = self.workspace / "project.json"
        self.sources: list[dict] = []
        self.clips: dict[str, dict] = {}
        self.order: list[str] = []
        self.exports: list[dict] = []
        self.settings = {"template": "plain", "title": "", "end_card": "", "layout": "auto", "style": "none",
                         "music": "", "featured_clip": None,
                         "pre_roll": PRE_ROLL, "post_roll": POST_ROLL,
                         "detector": "none", "ai_review": dict(REVIEW_DEFAULTS)}
        self.history = deque(maxlen=60)
        self.load()

    # ------------------------------------------------------------------ io

    def load(self) -> None:
        if not self.file.exists():
            return
        data = json.loads(self.file.read_text())
        self.sources = data.get("sources", [])
        self.clips = {c["id"]: c for c in data.get("clips", [])}
        self.order = [cid for cid in data.get("order", []) if cid in self.clips]
        self.exports = data.get("exports", [])
        saved = data.get("settings", {})
        # Pre/post roll aren't user settings; older saves carry the old, longer defaults.
        self.settings.update({k: v for k, v in saved.items() if k not in ("ai_review", "pre_roll", "post_roll")})
        # Projects from before AI review existed get its defaults (off).
        self.settings["ai_review"] = {**REVIEW_DEFAULTS, **(saved.get("ai_review") or {})}
        if self.settings.get("style") not in director.STYLE_NAMES:
            self.settings["style"] = "none"
        # Work that was interrupted by a restart is no longer running.
        for s in self.sources:
            s.setdefault("calls", [])  # projects from before calls existed
            s.setdefault("feedback", [])  # projects from before the walkthrough existed
            s.setdefault("tuning", None)
            s.setdefault("play", None)  # projects from before match trimming existed
            if s.get("analysis", {}).get("status") == "running":
                s["analysis"] = {"status": "interrupted", "message": "Analysis was interrupted. Run it again."}
        # Suggestions from before clips were capped, unless the user trimmed them.
        durations = {s["id"]: s["info"]["duration"] for s in self.sources}
        for c in self.clips.values():
            if (c["origin"] == "detected" and not c["edited"] and not c.get("story_original")
                    and c.get("anchor") is not None
                    and c["end"] - c["start"] > STRONG_MAX_CLIP and c["source_id"] in durations):
                c["start"], c["end"] = fit_window(c["start"], c["end"], c["anchor"], durations[c["source_id"]])
            plan = c.get("plan")
            if isinstance(plan, dict):
                for effect in plan.get("effects") or []:
                    if not effect.get("edited"):
                        effect["on"] = False
            if c.get("origin") == "detected" and "tags" not in c:
                review = c.get("review") or {}
                label = review.get("label") if review.get("status") == "done" else None
                c["tags"] = suggestion_tags(c.get("kinds") or kinds_from_reasons(c.get("reasons") or []), label)

    def save(self) -> None:
        with self.lock:
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.snapshot(), indent=1))
            tmp.replace(self.file)

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "sources": self.sources,
                "clips": [self.clips[cid] for cid in self.order],
                "order": list(self.order),
                "exports": self.exports,
                "settings": self.settings,
            }

    def reset(self) -> None:
        with self.lock:
            self.sources, self.clips, self.order, self.exports = [], {}, [], []
            self.history.clear()
            self.settings.update(template="plain", title="", end_card="", style="none", music="", featured_clip=None)
            self.save()

    # ------------------------------------------------------------- sources

    def source(self, source_id: str) -> dict:
        for s in self.sources:
            if s["id"] == source_id:
                return s
        raise ProjectError(f"Unknown source {source_id}")

    def add_source(self, info: MediaInfo, name: str, copied: bool = False) -> dict:
        with self.lock:
            for s in self.sources:
                if s["path"] == info.path:
                    return s  # importing the same file twice is a no-op
            kind = "long" if info.duration > LONG_RECORDING_SECONDS else "short"
            src = {
                "id": new_id("src"),
                "name": name,
                "path": info.path,
                "copied": copied,
                "kind": kind,
                "info": info.to_dict(),
                "goal_areas": [],
                "calls": [],  # the user's calls: what really happened at a moment
                "tuning": None,  # thresholds learned from those calls (None = defaults)
                "play": None,  # {"start", "end", "break": [a, b] | None}: the match itself (None = all of it)
                "analysis": {"status": "pending"},
                "preview": "original" if info.browser_safe else "pending",
                "imported_at": time.time(),
            }
            self.sources.append(src)
            if kind == "short":
                # Short phone clips are the highlight: include them right away.
                self._insert_clip(self._make_clip(src, 0.0, info.duration, "kept", "short-clip",
                                                  ["short clip, included whole"]))
            self.save()
            return src

    def remove_source(self, source_id: str) -> None:
        with self.lock:
            self.source(source_id)
            self.sources = [s for s in self.sources if s["id"] != source_id]
            for cid in [c for c in self.order if self.clips[c]["source_id"] == source_id]:
                self.order.remove(cid)
                del self.clips[cid]
            if self.settings.get("featured_clip") not in self.clips:
                self.settings["featured_clip"] = None
            self.save()

    def set_play(self, source_id: str, play: dict | None) -> dict:
        """Where the match is in a recording: kick-off, full time and an optional
        halftime break, in seconds. None (or the whole recording) clears it."""
        with self.lock:
            src = self.source(source_id)
            duration = src["info"]["duration"]
            if play:
                try:
                    start = float(play.get("start") or 0.0)
                    end = float(play["end"]) if play.get("end") is not None else duration
                    brk = [float(x) for x in play["break"]] if play.get("break") else None
                except (TypeError, ValueError, KeyError):
                    raise ProjectError("Match times must be numbers of seconds.") from None
                start, end = max(0.0, start), min(duration, end)
                if end - start < MIN_PLAY_SECONDS:
                    raise ProjectError("Full time must be at least a minute after kick-off.")
                if brk and not (start < brk[0] < brk[1] < end):
                    raise ProjectError("Halftime must start after kick-off and end before full time.")
                play = {"start": round(start, 2), "end": round(end, 2),
                        "break": [round(brk[0], 2), round(brk[1], 2)] if brk else None}
                if play["start"] == 0 and play["end"] >= round(duration, 2) and not brk:
                    play = None
            src["play"] = play or None
            self.save()
            return src

    def set_goal_areas(self, source_id: str, areas: list[dict]) -> dict:
        clean = []
        for a in areas[:4]:
            x, y, w, h = (float(a[k]) for k in ("x", "y", "w", "h"))
            x, y = min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)
            w, h = min(max(w, 0.0), 1.0 - x), min(max(h, 0.0), 1.0 - y)
            if w > 0.005 and h > 0.005:
                clean.append({"x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4)})
        with self.lock:
            src = self.source(source_id)
            src["goal_areas"] = clean
            self.save()
            return src

    def update_source(self, source_id: str, **fields) -> dict:
        with self.lock:
            src = self.source(source_id)
            src.update(fields)
            self.save()
            return src

    # --------------------------------------------------------------- clips

    def _make_clip(self, src: dict, start: float, end: float, status: str, origin: str,
                   reasons: list[str], anchor: float | None = None) -> dict:
        start, end = clamp_window(start, end, src["info"]["duration"], MIN_CLIP_SECONDS)
        return {
            "id": new_id("clip"),
            "source_id": src["id"],
            "start": start,
            "end": end,
            "status": status,
            "origin": origin,
            "reasons": reasons,
            "anchor": anchor,
            "edited": False,
            "suggested_trim": None,
            "rank": None,
            "review": None,
        }

    def _sort_key(self, clip: dict) -> tuple:
        idx = next((i for i, s in enumerate(self.sources) if s["id"] == clip["source_id"]), 1 << 30)
        return (idx, clip["start"])

    def _insert_clip(self, clip: dict) -> None:
        """Insert in source-then-time order, after anything the user arranged before it."""
        self.clips[clip["id"]] = clip
        key = self._sort_key(clip)
        pos = len(self.order)
        for i, cid in enumerate(self.order):
            if self._sort_key(self.clips[cid]) > key:
                pos = i
                break
        self.order.insert(pos, clip["id"])

    def clip(self, clip_id: str) -> dict:
        try:
            return self.clips[clip_id]
        except KeyError:
            raise ProjectError(f"Unknown clip {clip_id}") from None

    def add_manual_clip(self, source_id: str, start: float, end: float, reasons: list[str] | None = None,
                        anchor: float | None = None) -> dict:
        with self.lock:
            src = self.source(source_id)
            clip = self._make_clip(src, start, end, "kept", "manual", reasons or ["added by you"], anchor)
            clip["edited"] = True
            self._insert_clip(clip)
            self.save()
            return clip

    def update_clip(self, clip_id: str, **fields) -> dict:
        with self.lock:
            clip = self.clip(clip_id)
            src = self.source(clip["source_id"])
            original = clip
            clip = dict(original)  # validate the whole edit before publishing any field
            before = (clip["start"], clip["end"])
            if "expected" in fields and list(before) != fields["expected"]:
                raise ProjectError("This clip changed. Request a new proposal.")
            if "crop" in fields or "crop_end" in fields:
                for key in ("crop", "crop_end"):
                    if key not in fields:
                        continue
                    crop = fields[key]
                    if crop is not None and (isinstance(crop, bool) or not isinstance(crop, (int, float))
                                             or not 0 <= crop <= 1):
                        raise ProjectError("Crop position must be between 0 and 1.")
                    clip[key] = crop
                if clip.get("crop") is None:
                    if fields.get("crop_end") is not None:
                        raise ProjectError("Choose a starting crop before setting a pan.")
                    clip["crop_end"] = None
                clip["edited"] = True
            if "status" in fields:
                clip["selection_edited"] = True
                if fields["status"] not in STATUSES:
                    raise ProjectError(f"Status must be one of {', '.join(STATUSES)}")
                clip["status"] = fields["status"]
            if "start" in fields or "end" in fields:
                start = float(fields.get("start", clip["start"]))
                end = float(fields.get("end", clip["end"]))
                if not math.isfinite(start) or not math.isfinite(end):
                    raise ProjectError("Invalid clip time.")
                if end < start:
                    start, end = end, start
                clip["start"], clip["end"] = clamp_window(start, end, src["info"]["duration"], MIN_CLIP_SECONDS)
                clip["edited"] = True
            if fields.get("apply_trim") and clip.get("suggested_trim"):
                trim = clip["suggested_trim"]
                clip["start"], clip["end"] = clamp_window(trim["start"], trim["end"], src["info"]["duration"], MIN_CLIP_SECONDS)
                clip["edited"] = True
            plan_before = None
            if "effects" in fields:
                plan_before = copy.deepcopy(clip.get("plan"))
                self._apply_effects(clip, fields["effects"])
            after = (clip["start"], clip["end"])
            if before != after:
                director.follow_trim(clip, src, self.settings.get("style") or "none", before[0])
            if fields.get("status") in ("skipped", "candidate") and self.settings.get("featured_clip") == clip_id:
                self.settings["featured_clip"] = None
            original.update(clip)
            if plan_before is not None and plan_before != clip.get("plan"):
                self.history.append(("plan", clip_id, plan_before, copy.deepcopy(clip.get("plan"))))
            if before != after:
                self.history.append(("trim", clip_id, before, after))
            self.save()
            return original

    def _apply_effects(self, clip: dict, updates) -> None:
        """Mark the listed effects edited. Does not mark the clip itself edited."""
        if not isinstance(updates, list):
            raise ProjectError("Effects must be a list of edits.")
        plan = clip.get("plan")
        if not isinstance(plan, dict) or not isinstance(plan.get("effects"), list):
            raise ProjectError("This clip has no edit plan yet. Choose Cinematic or Hype first.")
        plan = copy.deepcopy(plan)
        by_id = {e.get("id"): e for e in plan["effects"]}
        allowed = {"on", "from", "to", "rate", "at", "hold", "in_dur", "out_dur", "dur",
                   "scale", "text", "anim", "target", "ease"}
        for upd in updates:
            if not isinstance(upd, dict):
                raise ProjectError("Unknown effect.")
            if upd.get("id") not in by_id:
                kind = str(upd.get("type") or "")
                if not kind and isinstance(upd.get("id"), str) and upd["id"].startswith("fx_"):
                    kind = upd["id"][3:]
                if kind not in ("speed", "freeze", "zoom", "text"):
                    raise ProjectError("Unknown effect.")
                effect = self._new_effect(kind)
                plan["effects"].append(effect)
                by_id[effect["id"]] = effect
            effect = by_id[upd["id"]]
            for key, value in upd.items():
                if key not in allowed:
                    continue
                self._check_effect_value(key, value)
                effect[key] = value
            effect["edited"] = True
        plan["edited_effects"] = [e["id"] for e in plan["effects"] if e.get("edited")]
        clip["plan"] = plan

    @staticmethod
    def _new_effect(kind: str) -> dict:
        """A blank effect the chat can fill in. The snapshot still has the old plan."""
        blank = {"id": f"fx_{kind}", "type": kind, "on": False, "edited": False, "reason": "set from the chat"}
        if kind == "freeze":
            blank.update(at=0.0, hold=0.8)
        elif kind == "speed":
            blank.update(**{"from": 0.0, "to": 0.2, "rate": 0.5})
        elif kind == "zoom":
            blank.update(at=0.0, in_dur=0.3, hold=0.8, out_dur=0.3, scale=1.35,
                         target={"x": 0.5, "y": 0.5}, ease="smooth")
        else:
            blank.update(at=0.0, dur=1.5, text="", anim="fade")
        return blank

    @staticmethod
    def _check_effect_value(key: str, value) -> None:
        if key == "on":
            if not isinstance(value, bool):
                raise ProjectError("An effect is on or off.")
            return
        if key == "text":
            if not isinstance(value, str) or len(value) > 60:
                raise ProjectError("Effect text must be 60 characters or fewer.")
            return
        if key in ("anim", "ease"):
            if not isinstance(value, str) or len(value) > 32:
                raise ProjectError("Unknown effect setting.")
            return
        if key == "target":
            if not isinstance(value, dict):
                raise ProjectError("Zoom target must be a point in the frame.")
            try:
                x, y = float(value.get("x", 0.5)), float(value.get("y", 0.5))
            except (TypeError, ValueError):
                raise ProjectError("Zoom target must be a point in the frame.") from None
            if not (0 <= x <= 1 and 0 <= y <= 1):
                raise ProjectError("Zoom target must stay inside the frame.")
            return
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ProjectError("Effect times must be numbers.") from None
        if not math.isfinite(number):
            raise ProjectError("Effect times must be numbers.")
        if key == "scale" and not 1 <= number <= 1.6:
            raise ProjectError("Zoom must stay between 1× and 1.6×.")
        if key == "rate" and not 0.5 <= number <= 1:
            raise ProjectError("Slow motion must stay between 0.5× and 1×.")
        if key in ("hold", "in_dur", "out_dur", "dur") and number < 0:
            raise ProjectError("An effect duration can't be negative.")

    def refresh_plans(self, source_id: str | None = None) -> None:
        """Rewrite effects the user has not edited, for the current style.

        Tagging a moment, removing a tag, or analysing again should show up
        in the title and the zoom without toggling the style. Edited effects
        are copied back. Style None leaves plans untouched.
        """
        style = self.settings.get("style") or "none"
        if style not in director.STYLES:
            return
        with self.lock:
            for clip in list(self.clips.values()):
                if source_id is not None and clip["source_id"] != source_id:
                    continue
                clip["plan"] = director.build_plan(clip, self.source(clip["source_id"]), style)

    def set_style(self, style: str) -> dict:
        if style not in director.STYLE_NAMES:
            raise ProjectError("Style must be none, cinematic or hype.")
        with self.lock:
            self.settings["style"] = style
            self.refresh_plans()
            self.save()
            return self.settings

    def rebuild_plan(self, clip_id: str) -> dict:
        style = self.settings.get("style") or "none"
        if style not in director.STYLES:
            raise ProjectError("Choose Cinematic or Hype before building an edit plan.")
        with self.lock:
            clip = self.clip(clip_id)
            src = self.source(clip["source_id"])
            before = copy.deepcopy(clip.get("plan"))
            clip["plan"] = director.build_plan(clip, src, style)
            if before != clip["plan"]:
                self.history.append(("plan", clip_id, before, copy.deepcopy(clip["plan"])))
            self.save()
            return clip

    def undo(self):
        with self.lock:
            while self.history:
                kind, cid, before, after = self.history.pop()
                if kind == "trim":
                    clip = self.clips.get(cid)
                    if not clip or (clip["start"], clip["end"]) != after:
                        continue
                    old_start = clip["start"]
                    clip["start"], clip["end"] = before
                    director.follow_trim(clip, self.source(clip["source_id"]), self.settings.get("style") or "none", old_start)
                elif kind == "plan":
                    clip = self.clips.get(cid)
                    if not clip or clip.get("plan") != after:
                        continue
                    if before is None:
                        clip.pop("plan", None)
                    else:
                        clip["plan"] = before
                elif kind == "caption":
                    clip = self.clips.get(cid)
                    if not clip or (clip.get("caption") or "") != after:
                        continue
                    clip["caption"] = before
                elif kind == "status":
                    # Only clips still as the edit left them; the user may have changed some since.
                    still = [c for c in before if c in self.clips and self.clips[c]["status"] == after[c]]
                    if not still:
                        continue
                    for c in still:
                        self.clips[c]["status"] = before[c]
                else:
                    if kind == "story":
                        changed, before = before
                        for key, saved in changed.items():
                            current = self.clips.get(key)
                            if not current or current.get("selection_edited") != saved.get("selection_edited"):
                                continue
                            if any(current.get(k) != after[key].get(k) for k in ("status", "start", "end")):
                                continue
                            old_start = current["start"]
                            for k in ("status", "start", "end", "story_original"):
                                if k in saved:
                                    current[k] = saved[k]
                                else:
                                    current.pop(k, None)
                            if current.get("plan") != after[key].get("plan"):
                                # The user changed style or effects after building.
                                director.follow_trim(current, self.source(current["source_id"]),
                                                     self.settings["style"], old_start)
                            elif "plan" in saved:
                                current["plan"] = saved["plan"]
                            else:
                                current.pop("plan", None)
                    # Preserve newly added clips and ignore clips since deleted.
                    present = set(before).intersection(self.order)
                    restored = iter(i for i in before if i in present)
                    self.order = [next(restored) if i in present else i for i in self.order]
                self.save()
                return {"kind": kind, "clip_id": cid}
            raise ProjectError("No edit to undo.")

    def set_caption(self, clip_id: str, text: str) -> str:
        """The recap lower third for one clip. The words are the user's."""
        text = " ".join(str(text or "").split())
        if len(text) > 60:
            raise ProjectError("A caption must be 60 characters or fewer.")
        with self.lock:
            clip = self.clip(clip_id)
            before = clip.get("caption") or ""
            if before == text:
                return text
            clip["caption"] = text
            self.history.append(("caption", clip_id, before, text))
            self.save()
            return text

    def delete_clip(self, clip_id: str) -> None:
        with self.lock:
            clip = self.clip(clip_id)
            del self.clips[clip_id]
            if self.settings.get("featured_clip") == clip_id:
                self.settings["featured_clip"] = None
            self.order.remove(clip_id)
            # The call still says what happened at that moment.
            for call in self.source(clip["source_id"]).get("calls", []):
                if call.get("clip_id") == clip_id:
                    call["clip_id"] = None
            self.save()

    # --------------------------------------------------------------- calls

    def add_call(self, source_id: str, t: float, label: str, clip_id: str | None = None) -> dict:
        """Record what really happened at ``t``. One call per clip, and a call
        near an earlier one without a clip replaces it."""
        if label not in CALL_LABELS:
            raise ProjectError(f"Call must be one of {', '.join(CALL_LABELS)}")
        t = float(t)
        with self.lock:
            src = self.source(source_id)
            if not math.isfinite(t) or not 0 <= t <= src["info"]["duration"]:
                raise ProjectError("That time isn't in this recording.")
            if clip_id is not None and self.clip(clip_id)["source_id"] != source_id:
                raise ProjectError("That clip belongs to another recording.")
            calls = src.setdefault("calls", [])
            same = [c for c in calls if (clip_id and c.get("clip_id") == clip_id)
                    or (not c.get("clip_id") and not clip_id and abs(c["t"] - t) < SAME_CALL_SECONDS)]
            call = same[0] if same else {"id": new_id("call")}
            call.update(t=round(t, 2), label=label, clip_id=clip_id, at=time.time())
            if not same:
                calls.append(call)
            calls.sort(key=lambda c: c["t"])
            self.refresh_plans(source_id)
            self.save()
            return call

    def remove_call(self, source_id: str, call_id: str) -> None:
        with self.lock:
            src = self.source(source_id)
            calls = src.get("calls", [])
            if not any(c["id"] == call_id for c in calls):
                raise ProjectError(f"Unknown call {call_id}")
            src["calls"] = [c for c in calls if c["id"] != call_id]
            self.refresh_plans(source_id)
            self.save()

    def add_feedback(self, source_id: str, identify: str, t: float, clip_id: str | None = None,
                     note: str = "", suggested: list[str] | None = None) -> dict:
        """Remember what the walkthrough was told this moment actually is.

        One answer per clip; a second answer replaces the first. The workspace
        file ``feedback.md`` is rewritten so a later tuning pass can read it.
        """
        if identify not in FEEDBACK_LABELS:
            raise ProjectError(f"Identify must be one of {', '.join(FEEDBACK_LABELS)}")
        note = " ".join(str(note or "").split())
        if len(note) > 200:
            raise ProjectError("Keep the note to 200 characters.")
        t = float(t)
        with self.lock:
            src = self.source(source_id)
            if not math.isfinite(t) or not 0 <= t <= src["info"]["duration"]:
                raise ProjectError("That time isn't in this recording.")
            if clip_id is not None and self.clip(clip_id)["source_id"] != source_id:
                raise ProjectError("That clip belongs to another recording.")
            items = src.setdefault("feedback", [])
            if clip_id:
                items[:] = [f for f in items if f.get("clip_id") != clip_id]
            entry = {
                "id": new_id("fb"), "t": round(t, 2), "identify": identify, "clip_id": clip_id,
                "suggested": [str(s) for s in (suggested or [])][:4], "note": note, "at": time.time(),
            }
            items.append(entry)
            items.sort(key=lambda f: f["t"])
            self.save()
            self.write_feedback_file()
            return entry

    def write_feedback_file(self) -> Path:
        """A plain log of walkthrough answers, for the next local tuning pass."""
        lines = [
            "# Walkthrough feedback",
            "",
            "What you said each suggestion actually was. Goals, saves, chances,",
            "tackles and \"not a highlight\" are also calls, so Re-tune can use them.",
            "Shot, buildup, foul and assist stay here for a later pass.",
            "",
        ]
        for src in self.sources:
            items = src.get("feedback") or []
            if not items:
                continue
            lines.append(f"## {src['name']}")
            lines.append("")
            for i, item in enumerate(items, 1):
                clip = self.clips.get(item.get("clip_id") or "")
                window = ""
                if clip:
                    window = f" (clip {_clock(clip['start'])}–{_clock(clip['end'])})"
                suggested = ", ".join(item.get("suggested") or []) or "no tag"
                said = FEEDBACK_TEXT.get(item["identify"], item["identify"])
                lines.append(f"- {i}. {_clock(item['t'])}{window}: suggested as {suggested}. You said **{said}**.")
                if item.get("note"):
                    lines.append(f"  {item['note']}")
            lines.append("")
        path = self.workspace / "feedback.md"
        path.write_text("\n".join(lines).rstrip() + "\n")
        return path

    def reorder(self, ids: list[str]) -> None:
        """Set the order of the given clips; clips not listed keep their relative place after them."""
        with self.lock:
            ids = list(dict.fromkeys(i for i in ids if i in self.clips))
            rest = [i for i in self.order if i not in ids]
            if self.order != ids + rest:
                self.history.append(("order", None, self.order.copy(), ids + rest))
            self.order = ids + rest
            self.save()

    def apply_detection(self, source_id: str, moments: list[Moment]) -> list[dict]:
        """Replace untouched suggestions for a source with fresh ones."""
        with self.lock:
            src = self.source(source_id)
            if src["kind"] == "short":
                clip = next((self.clips[c] for c in self.order
                             if self.clips[c]["source_id"] == source_id and self.clips[c]["origin"] == "short-clip"), None)
                if clip is not None:
                    clip["suggested_trim"] = moments[0].to_dict() if moments else None
                self.save()
                return [clip] if clip else []

            stale = [cid for cid in self.order
                     if self.clips[cid]["source_id"] == source_id
                     and self.clips[cid]["origin"] == "detected"
                     and self.clips[cid]["status"] == "candidate"
                     and not self.clips[cid]["edited"]
                     and cid != self.settings.get("featured_clip")
                     and not director.has_user_edits(self.clips[cid])]
            for cid in stale:
                self.order.remove(cid)
                del self.clips[cid]
            # Don't re-suggest a moment the user already kept, skipped or edited.
            existing = [self.clips[c] for c in self.order if self.clips[c]["source_id"] == source_id]
            added = []
            for m in merge_overlapping(moments):
                if any(c["start"] < m.end and m.start < c["end"] for c in existing):
                    continue
                clip = self._make_clip(src, m.start, m.end, "candidate", "detected", m.reasons, m.anchor)
                clip["rank"] = m.rank
                clip["kinds"] = list(m.kinds)
                clip["tags"] = suggestion_tags(m.kinds)
                self._insert_clip(clip)
                added.append(clip)
            self.refresh_plans(source_id)
            self.save()
            return added

    def auto_reel(self, target: float | None) -> dict:
        """Keep the strongest untouched suggestions until the reel runs about
        ``target`` seconds (None: keep every suggestion).

        Strongest means rank, so AI review and the user's calls already count;
        with several recordings their #1s come first, then their #2s. Clips the
        user kept or skipped stay as they are, and a suggestion the AI reviewer
        called "not a highlight" is left out. One undo puts it all back."""
        with self.lock:
            index = {s["id"]: i for i, s in enumerate(self.sources)}
            style = self.settings.get("style")
            total = sum(director.played_length(c, style) for c in self.reel())
            pool = [self.clips[cid] for cid in self.order
                    if self.clips[cid]["origin"] == "detected" and self.clips[cid]["status"] == "candidate"
                    and not ((self.clips[cid].get("review") or {}).get("status") == "done"
                             and self.clips[cid]["review"].get("label") == "other")]
            pool.sort(key=lambda c: (c.get("rank") is None, c.get("rank") or 0,
                                     index.get(c["source_id"], 0), c["start"]))
            kept: list[str] = []
            for c in pool:
                length = director.played_length(c, style)
                if target is not None:
                    if total >= target:
                        break
                    if total + length > target * AUTO_OVERSHOOT and (kept or total):
                        continue  # too long to fit; a shorter, weaker one may
                c["status"] = "kept"
                kept.append(c["id"])
                total += length
            if kept:
                self.history.append(("status", None, {c: "candidate" for c in kept}, {c: "kept" for c in kept}))
                self.save()
            left = sum(1 for c in pool if c["status"] == "candidate")
            return {"kept": kept, "seconds": round(total, 1), "left": left}

    def feature_clip(self, clip_id: str | None) -> None:
        with self.lock:
            if clip_id is not None and self.clip(clip_id)["status"] == "skipped":
                raise ProjectError("Keep this play before featuring it.")
            self.settings["featured_clip"] = clip_id
            self.save()

    def instagram_story(self, target: float) -> dict:
        if isinstance(target, bool) or not isinstance(target, (int, float)) or not 12 <= target <= 90:
            raise ProjectError("Instagram Reel target must be between 12 and 90 seconds.")
        with self.lock:
            updates, ids = story.build([self.clips[key] for key in self.order], self.sources, self.settings, target)
            before, after = {}, {}
            style = self.settings["style"]
            for key, update in updates.items():
                clip = self.clips[key]
                if all(clip.get(k) == v for k, v in update.items()):
                    continue
                before[key] = copy.deepcopy(clip)
                clip.update(update)
                if not clip.get("story_original"):
                    clip.pop("story_original", None)
                if (clip["start"], clip["end"]) != (before[key]["start"], before[key]["end"]):
                    director.follow_trim(clip, self.source(clip["source_id"]), style, before[key]["start"])
                after[key] = copy.deepcopy(clip)
            slots = iter(ids)
            order = [next(slots) if self.clips[k]["status"] == "kept" else k for k in self.order]
            reordered = order != self.order
            if before or reordered:
                self.history.append(("story", None, (before, self.order.copy()), after))
                self.order = order
                self.save()
            total = sum(director.played_length(c, style) for c in self.reel())
            if ids and self.settings.get("end_card"):
                total += END_SECONDS
            return {"kept": [k for k in ids if k in before], "seconds": round(total, 1),
                    "left": sum(c["status"] == "candidate" for c in self.clips.values()),
                    "reordered": reordered, "changed": bool(before or reordered)}

    def reel(self) -> list[dict]:
        return [self.clips[cid] for cid in self.order if self.clips[cid]["status"] == "kept"]

    def reel_signature(self, layout: str | None = None) -> str:
        """A fingerprint of everything an export reads: the kept clips in order,
        their trims, framing and plans, the look, the shape and the recap text.
        An export whose signature differs from the current one is out of date."""
        with self.lock:
            st = self.settings
            instagram = st.get("template") == "instagram"
            recap = instagram or st.get("template") == "recap"
            if instagram:
                layout = "portrait"
            style = st.get("style") or "none"
            sources = {s["id"]: s for s in self.sources}
            clips = []
            for c in self.reel():
                row = {"id": c["id"], "source": c["source_id"], "start": c["start"], "end": c["end"],
                       "crop": c.get("crop")}
                if instagram:
                    row["crop_end"] = c.get("crop_end")
                if recap:
                    row["caption"] = c.get("caption", "")
                    row["board"] = sources.get(c["source_id"], {}).get("scoreboard", {})
                if style != "none":
                    row["plan"] = c.get("plan")
                clips.append(row)
            payload = {
                "layout": layout or st.get("layout") or "auto", "style": style, "recap": recap,
                "title": st.get("title", "") if recap else "", "end": st.get("end_card", "") if recap else "",
                "clips": clips,
            }
            if instagram:
                music = st.get("music", "")
                payload.update(template="instagram", music=music)
                if music:
                    try:
                        payload["music_mtime"] = Path(music).stat().st_mtime_ns
                    except OSError:
                        payload["music_mtime"] = None
        return hashlib.sha1(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:16]

    def add_export(self, record: dict) -> None:
        with self.lock:
            self.exports.insert(0, record)
            self.save()
