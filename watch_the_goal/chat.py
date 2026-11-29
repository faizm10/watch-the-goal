"""A chat that edits the reel. Claude or ChatGPT sees the clip list, never the footage.

The model returns a short reply and a list of edits. This module checks each
one and applies it through the same project methods the buttons use, so a trim
still moves the hold and the result is saved in the project.
"""

from __future__ import annotations

import json
import re

from . import director, writer
from .project import CALL_LABELS, STATUSES, ProjectError

SYSTEM = (
    "You edit a soccer highlight reel in a local app. You cannot see the video, "
    "only the clip list in the user message. Reply with JSON only, no markdown: "
    '{"say":"one short sentence","edits":[...]}. '
    "say is under 140 characters and tells the user what you changed. "
    "edits has at most 12 items, and only these shapes: "
    '{"op":"trim","n":1,"start":600.0,"end":612.0} with absolute seconds from the list, or '
    '{"op":"trim","n":1,"cut_start":2,"cut_end":1} where a positive cut_start removes seconds '
    "from the beginning and a negative one starts earlier, and cut_end works the same at the end; "
    '{"op":"status","n":1,"status":"kept"} or "skipped" or "candidate" '
    "(candidate takes it out of the reel and back to suggestions); "
    '{"op":"style","style":"cinematic"} or "hype" or "none"; '
    '{"op":"layout","layout":"landscape"} or "portrait" or "square" or "auto"; '
    '{"op":"hold","n":1,"at":8.0,"hold":0.8} where at is seconds after the clip start '
    "and hold is how long the frame stays. If they trim and set a hold together, "
    "at is measured from the clip's new start; "
    '{"op":"effect","n":1,"type":"freeze","on":false} where type is speed, freeze, zoom or text; '
    '{"op":"order","order":[2,1,3]} using the n numbers; '
    '{"op":"call","n":1,"label":"goal"} where label is goal, save, near_miss, chance, tackle or other. '
    "n is the number in the list. 1, 2, 3 are the reel. 101 and up are suggestions. "
    "Do not invent clips, times, players or scores. If the list is not enough, say so and return no edits."
)

_LAYOUTS = ("auto", "landscape", "portrait", "square")
_RANK = {"style": 0, "layout": 0, "trim": 1, "hold": 2, "effect": 2, "status": 3, "call": 4, "order": 5}
_EFFECTS = {"speed": "speed", "slow": "speed", "freeze": "freeze", "hold": "freeze",
            "zoom": "zoom", "text": "text", "title": "text"}


def listing(project) -> str:
    """The clip list a model is allowed to see. No file names and no paths."""
    style = project.settings.get("style") or "none"
    layout = project.settings.get("layout") or "auto"
    lines = [f"Style: {style}. Shape: {layout}.", "Reel. n is the number on the reel."]
    reel = project.reel()
    lines.append("(no clips in the reel)" if not reel else "")
    lines.extend(_describe(n, clip, project) for n, clip in enumerate(reel, 1))
    pending = suggestions(project)
    if pending:
        lines.append("Suggestions not in the reel. n starts at 101. status kept adds one.")
        lines.extend(_describe(n, clip, project) for n, clip in enumerate(pending, 101))
    return "\n".join(line for line in lines if line)


def suggestions(project) -> list[dict]:
    index = {s["id"]: i for i, s in enumerate(project.sources)}
    items = [project.clips[cid] for cid in project.order if project.clips[cid]["status"] == "candidate"]
    items.sort(key=lambda c: (c.get("rank") is None, c.get("rank") or 0, index.get(c["source_id"], 0), c["start"]))
    return items


def numbers(project) -> dict[int, dict]:
    found = {n: clip for n, clip in enumerate(project.reel(), 1)}
    found.update({n: clip for n, clip in enumerate(suggestions(project), 101)})
    return found


def prompt(board: str, history: list[dict], message: str) -> str:
    earlier = ""
    if history:
        turns = [f"User: {turn['user']}\nYou: {turn['say']}" for turn in history[-4:]]
        earlier = "Earlier in this chat:\n" + "\n".join(turns) + "\n\n"
    return f"{earlier}Current reel:\n{board}\n\nThe user said: {message}\n\nReply with JSON only."


def parse_reply(raw: str) -> dict:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise writer.WriterError("The model didn't return an edit. Try again.")
    try:
        obj = json.loads(text[start:end + 1])
    except ValueError:
        raise writer.WriterError("The model's edit couldn't be read. Try again.") from None
    if not isinstance(obj, dict):
        raise writer.WriterError("The model's edit couldn't be read. Try again.")
    say = " ".join(str(obj.get("say") or "").split())[:240]
    edits = obj.get("edits") if isinstance(obj.get("edits"), list) else []
    edits = [e for e in edits if isinstance(e, dict)][:12]
    if not say:
        say = "Done." if edits else "Nothing to change."
    return {"say": say, "edits": edits}


def apply_edits(project, edits) -> tuple[list[dict], list[str]]:
    """Apply the model's edits. One bad edit is skipped; the rest still run."""
    if not isinstance(edits, list):
        return [], ["No edits came back."]
    ordered = sorted(edits[:12], key=lambda e: _RANK.get(str((e or {}).get("op")), 9))
    found = numbers(project)
    applied, notes = [], []
    cinema = False
    for edit in ordered:
        if not isinstance(edit, dict):
            continue
        try:
            row, turned_on = _one(project, edit, found)
        except ProjectError as exc:
            notes.append(str(exc))
            continue
        if row is None:
            notes.append("That isn't something the chat can change.")
            continue
        cinema = cinema or turned_on
        applied.append(row)
    if cinema:
        notes.append("Cinema is on, so the hold is saved into the export.")
    return applied, notes


def _describe(n: int, clip: dict, project) -> str:
    length = max(0.0, float(clip["end"]) - float(clip["start"]))
    bits = [
        f"{n}. {writer.clock(clip['start'])}–{writer.clock(clip['end'])} "
        f"({float(clip['start']):.1f}–{float(clip['end']):.1f}s, {length:.1f}s)"
    ]
    tags = [t for t in (clip.get("tags") or []) if t]
    if tags:
        bits.append("tags " + ", ".join(tags))
    reason = next((r for r in clip.get("reasons") or [] if r and r != "added by you"), "")
    if reason:
        bits.append(reason)
    src = project.source(clip["source_id"])
    call = next((x["label"] for x in src.get("calls", []) if x.get("clip_id") == clip["id"]), None)
    if call:
        bits.append("call " + call.replace("_", " "))
    plan = clip.get("plan") if isinstance(clip.get("plan"), dict) else None
    if plan:
        for effect in plan.get("effects") or []:
            if effect.get("type") == "freeze":
                state = "on" if effect.get("on", True) else "off"
                bits.append(f"hold {effect.get('at')}s into the clip for {effect.get('hold')}s ({state})")
            elif effect.get("type") in ("speed", "zoom", "text") and effect.get("on") is False:
                bits.append(f"{effect['type']} off")
    return ". ".join(bits) + "."


def _num(edit: dict, key: str):
    if key not in edit or edit[key] is None:
        return None
    try:
        value = float(edit[key])
    except (TypeError, ValueError):
        raise ProjectError("Times have to be numbers.") from None
    return value


def _clip(edit: dict, found: dict[int, dict]):
    try:
        n = int(edit.get("n"))
    except (TypeError, ValueError):
        raise ProjectError("Say which clip, by its number.") from None
    clip = found.get(n)
    if clip is None:
        raise ProjectError(f"Clip {n} isn't in the list.")
    return n, clip


def _ensure_style(project) -> bool:
    """Cinema, so a hold has a plan to live on. True when this call turned it on."""
    style = project.settings.get("style") or "none"
    if style in director.STYLES:
        return False
    project.set_style("cinematic")
    return True


def _one(project, edit: dict, found: dict[int, dict]):
    op = str(edit.get("op") or "")
    if op == "style":
        project.set_style(str(edit.get("style") or ""))
        return {"op": "style", "style": project.settings["style"]}, False
    if op == "layout":
        layout = str(edit.get("layout") or "")
        if layout not in _LAYOUTS:
            raise ProjectError("Shape is auto, landscape, portrait or square.")
        with project.lock:
            project.settings["layout"] = layout
            project.save()
        return {"op": "layout", "layout": layout}, False
    if op == "order":
        nums = edit.get("order")
        if not isinstance(nums, list) or not nums:
            raise ProjectError("Give the new order as clip numbers.")
        ids = []
        for n in nums:
            try:
                clip = found.get(int(n))
            except (TypeError, ValueError):
                clip = None
            if clip is not None:
                ids.append(clip["id"])
        if not ids:
            raise ProjectError("Those clip numbers aren't in the list.")
        project.reorder(ids)
        return {"op": "order", "ids": ids}, False
    if op not in ("trim", "status", "hold", "effect", "call"):
        return None, False

    n, clip = _clip(edit, found)
    if op == "trim":
        start, end = float(clip["start"]), float(clip["end"])
        if _num(edit, "start") is not None:
            start = _num(edit, "start")
        elif _num(edit, "cut_start") is not None:
            start += _num(edit, "cut_start")
        if _num(edit, "end") is not None:
            end = _num(edit, "end")
        elif _num(edit, "cut_end") is not None:
            end -= _num(edit, "cut_end")
        updated = project.update_clip(clip["id"], start=start, end=end)
        return {"op": "trim", "n": n, "id": clip["id"], "start": updated["start"], "end": updated["end"]}, False
    if op == "status":
        status = edit.get("status")
        if status not in STATUSES:
            raise ProjectError("A clip can be kept, skipped, or taken out of the reel.")
        project.update_clip(clip["id"], status=status)
        return {"op": "status", "n": n, "id": clip["id"], "status": status}, False
    if op == "call":
        label = str(edit.get("label") or "")
        if label not in CALL_LABELS:
            raise ProjectError("A call is goal, save, near miss, chance, tackle, or other.")
        t = clip.get("anchor")
        if t is None:
            t = (float(clip["start"]) + float(clip["end"])) / 2
        project.add_call(clip["source_id"], t, label, clip["id"])
        return {"op": "call", "n": n, "id": clip["id"], "label": label}, False
    turned_on = _ensure_style(project)
    if op == "hold":
        _ready_effect(project, clip["id"], "freeze")
        effect = {"id": "fx_freeze", "on": True}
        fresh = project.clip(clip["id"])
        duration = max(0.0, float(fresh["end"]) - float(fresh["start"]))
        if _num(edit, "at") is not None:
            effect["at"] = round(min(duration, max(0.0, _num(edit, "at"))), 3)
        if _num(edit, "hold") is not None:
            effect["hold"] = round(min(3.0, max(0.0, _num(edit, "hold"))), 3)
        if isinstance(edit.get("on"), bool):
            effect["on"] = edit["on"]
        project.update_clip(clip["id"], effects=[effect])
        return {"op": "hold", "n": n, "id": clip["id"]}, turned_on
    kind = _EFFECTS.get(str(edit.get("type") or ""))
    if not kind:
        raise ProjectError("Effects are slow, hold, zoom and title.")
    _ready_effect(project, clip["id"], kind)
    effect = {"id": f"fx_{kind}"}
    if isinstance(edit.get("on"), bool):
        effect["on"] = edit["on"]
    if kind == "text" and isinstance(edit.get("text"), str):
        effect["text"] = edit["text"][:60]
    project.update_clip(clip["id"], effects=[effect])
    return {"op": "effect", "n": n, "id": clip["id"], "type": kind}, turned_on


def _ready_effect(project, clip_id: str, kind: str) -> None:
    """Make sure the plan has this effect, so a hold can be set on a straight clip."""
    clip = project.clip(clip_id)
    plan = clip.get("plan") if isinstance(clip.get("plan"), dict) else None
    if plan is None:
        style = project.settings.get("style") or "none"
        plan = director.build_plan(clip, project.source(clip["source_id"]), style) or {
            "style": style, "effects": [], "edited_effects": [],
        }
        clip["plan"] = plan
    effects = plan.setdefault("effects", [])
    if any(e.get("type") == kind for e in effects):
        return
    blank = {"id": f"fx_{kind}", "type": kind, "on": True, "edited": False, "reason": "set from the chat"}
    if kind == "freeze":
        blank.update(at=0.0, hold=0.8)
    elif kind == "speed":
        blank.update(**{"from": 0.0, "to": 0.2, "rate": 0.5})
    elif kind == "zoom":
        blank.update(at=0.0, in_dur=0.3, hold=0.8, out_dur=0.3, scale=1.35, target={"x": 0.5, "y": 0.5}, ease="smooth")
    else:
        blank.update(at=0.0, dur=1.5, text="", anim="fade")
    effects.append(blank)
