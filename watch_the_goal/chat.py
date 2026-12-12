"""A chat that edits the reel. Claude or ChatGPT sees the clip list, never the footage.

The model returns a short reply and a list of edits. This module checks each
one and applies it through the same project methods the buttons use, so a trim
still moves the hold and the result is saved in the project.
"""

from __future__ import annotations

import json
import re

from . import director, writer
from .detect import area_label
from .project import CALL_LABELS, STATUSES, ProjectError

SYSTEM = (
    "You edit a soccer highlight reel in a local app. You cannot see the video, "
    "only the clip list in the user message. Reply with JSON only, no markdown: "
    '{"say":"one short sentence","edits":[...]}. '
    "say is under 140 characters and tells the user what you changed. "
    "edits has at most 24 items, and only these shapes: "
    '{"op":"trim","n":1,"start":600.0,"end":612.0} with absolute seconds from the list, or '
    '{"op":"trim","n":1,"cut_start":2,"cut_end":1} where a positive cut_start removes seconds '
    "from the beginning and a negative one starts earlier, and cut_end works the same at the end; "
    '{"op":"status","n":1,"status":"kept"} or "skipped" or "candidate" '
    "(candidate takes it out of the reel and back to suggestions); "
    '{"op":"style","style":"cinematic"} or "hype" or "none"; '
    '{"op":"layout","layout":"landscape"} or "portrait" or "square" or "auto"; '
    '{"op":"template","template":"recap"} or "plain" or "instagram"; '
    '{"op":"title","text":"the opening title"}; '
    '{"op":"end","text":"the end card"}; '
    '{"op":"score","score":"1-0","home":"Worker","away":"Naanstp"}; '
    '{"op":"hold","n":1,"at":8.0,"hold":0.8} where at is seconds after the clip start '
    "and hold is how long the frame stays. If they trim and set a hold together, "
    "at is measured from the clip's new start; "
    '{"op":"effect","n":1,"type":"speed","on":true,"from":6,"to":8,"rate":0.5} '
    "where from and to are seconds after the clip start and rate stays between 0.5 and 1; "
    '{"op":"effect","n":1,"type":"freeze","on":false} where type is speed, freeze, zoom or text; '
    '{"op":"effect","n":1,"type":"zoom","on":true,"aim":"other","scale":1.45} '
    "where aim is left, right, centre, or other, meaning the end that is not the current zoom, "
    "and scale stays between 1 and 1.6; "
    '{"op":"effect","n":1,"type":"text","on":true,"text":"the user\'s exact words"}; '
    '{"op":"caption","n":1,"text":"the user\'s exact words"} for the lower-third caption; '
    '{"op":"order","order":[2,1,3]} using the n numbers; '
    '{"op":"call","n":1,"label":"goal"} where label is goal, save, near_miss, chance, tackle or other. '
    "n is the number in the list. 1, 2, 3 are the reel. 101 and up are suggestions. "
    "Apply the edit. Do not refuse a caption, title, score, zoom, hold or trim you can write with these shapes. "
    "Copy the user's words exactly. When they say the other goal, use aim other. "
    "A caption, title, end card or score enables Recap on a plain cut. Keep Instagram in portrait for those edits. "
    "Do not invent a clip number or a time that is not in the list."
)

_LAYOUTS = ("auto", "landscape", "portrait", "square")
_RANK = {
    "style": 0, "layout": 0, "template": 0, "title": 0, "end": 0, "score": 0,
    "trim": 1, "hold": 2, "effect": 2, "caption": 2, "status": 3, "call": 4, "order": 5,
}
_LEFT = {"x": 0.2, "y": 0.5}
_RIGHT = {"x": 0.8, "y": 0.5}
_EFFECTS = {"speed": "speed", "slow": "speed", "freeze": "freeze", "hold": "freeze",
            "zoom": "zoom", "text": "text", "title": "text"}


def listing(project) -> str:
    """The clip list a model is allowed to see. No file names and no paths."""
    style = project.settings.get("style") or "none"
    template = project.settings.get("template") or "plain"
    layout = "portrait" if template == "instagram" else project.settings.get("layout") or "auto"
    title = project.settings.get("title") or ""
    end = project.settings.get("end_card") or ""
    lines = [
        f"Style: {style}. Shape: {layout}. Reel type: {template}.",
        f"Opening title: “{title}”. End card: “{end}”. Scoreboard: {_score_line(project)}.",
        _goal_line(project),
        "Reel. n is the number on the reel.",
    ]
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
    edits = [e for e in edits if isinstance(e, dict)][:24]
    if not say:
        say = "Done." if edits else "Nothing to change."
    return {"say": say, "edits": edits}


def apply_edits(project, edits) -> tuple[list[dict], list[str]]:
    """Apply the model's edits. One bad edit is skipped; the rest still run."""
    if not isinstance(edits, list):
        return [], ["No edits came back."]
    ordered = sorted(edits[:24], key=lambda e: _RANK.get(str((e or {}).get("op")), 9))
    found = numbers(project)
    applied, notes = [], []
    cinema = False
    recap = False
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
        recap = recap or bool(row.pop("opened_recap", False))
        applied.append(row)
    if cinema:
        notes.append("Cinema is on, so the hold is saved into the export.")
    if recap:
        notes.append("Recap is on, so those words are saved into the export.")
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
            elif effect.get("type") == "zoom":
                state = "on" if effect.get("on") is True else "off"
                bits.append(f"zoom {state} at {_where(src, effect.get('target'))}")
            elif effect.get("type") == "text":
                state = "on" if effect.get("on") is True else "off"
                bits.append(f"title {state} “{effect.get('text') or ''}”")
            elif effect.get("type") == "speed" and effect.get("on") is False:
                bits.append("speed off")
    caption = " ".join(str(clip.get("caption") or "").split())
    bits.append(f"caption “{caption}”" if caption else "no caption")
    return ". ".join(bits) + "."


def _goal_line(project) -> str:
    marked = []
    for src in project.sources:
        for label, point in _sides(src).values():
            if label in ("left end", "right end"):
                continue
            marked.append(f"{label} at {point['x']:.2f},{point['y']:.2f}")
    if not marked:
        return "No goals marked. Zoom left, right, or other aims at the two ends of the frame."
    return "Goals: " + "; ".join(marked) + "."


def _sides(source) -> dict[str, tuple[str, dict]]:
    """Left and right ends. A marked goal replaces the end on its side."""
    sides = {"left": ("left end", dict(_LEFT)), "right": ("right end", dict(_RIGHT))}
    for i, area in enumerate(source.get("goal_areas") or []):
        try:
            x = min(1.0, max(0.0, float(area["x"]) + float(area.get("w") or 0) / 2))
            y = min(1.0, max(0.0, float(area["y"]) + float(area.get("h") or 0) / 2))
        except (KeyError, TypeError, ValueError):
            continue
        side = "left" if x < 0.5 else "right"
        sides[side] = (area_label(area, i), {"x": round(x, 4), "y": round(y, 4)})
    return sides


def _point(target) -> dict:
    try:
        x = float((target or {}).get("x", 0.5))
        y = float((target or {}).get("y", 0.5))
    except (TypeError, ValueError):
        return {"x": 0.5, "y": 0.5}
    return {"x": x, "y": y}


def _where(source, target) -> str:
    point = _point(target)
    if abs(point["x"] - 0.5) < 0.08:
        return "centre"
    nearest = min(_sides(source).values(), key=lambda item: abs(item[1]["x"] - point["x"]))
    if abs(nearest[1]["x"] - point["x"]) <= 0.12:
        return nearest[0]
    return f"{point['x']:.2f},{point['y']:.2f}"


def _resolve_aim(source, clip, aim: str) -> tuple[dict, str]:
    sides = _sides(source)
    key = " ".join(str(aim).lower().replace("_", " ").split())
    aliases = {
        "left": "left", "left goal": "left", "left end": "left",
        "right": "right", "right goal": "right", "right end": "right",
        "centre": "centre", "center": "centre", "middle": "centre",
        "other": "other", "other goal": "other", "the other": "other",
        "the other goal": "other", "opposite": "other",
    }
    pick = aliases.get(key)
    if pick is None:
        raise ProjectError("Aim the zoom at the left goal, the right goal, the centre, or the other goal.")
    if pick == "centre":
        return {"x": 0.5, "y": 0.5}, "centre"
    if pick == "other":
        zoom = next((e for e in ((clip.get("plan") or {}).get("effects") or []) if e.get("type") == "zoom"), None)
        current = _point((zoom or {}).get("target"))
        reasons = " ".join(clip.get("reasons") or []).lower()
        if abs(current["x"] - 0.5) < 0.08:
            if "left" in reasons and "right" not in reasons:
                pick = "right"
            elif "right" in reasons and "left" not in reasons:
                pick = "left"
            else:
                pick = "right"
        else:
            pick = "right" if current["x"] < 0.5 else "left"
    label, point = sides[pick]
    return dict(point), label


def _words(value) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise ProjectError("Say the words for the caption.")
    if len(text) > 60:
        text = text[:59].rstrip(" ,.;:-") + "…"
    return text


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


def _score_line(project) -> str:
    parts = []
    for src in project.sources:
        board = src.get("scoreboard") or {}
        bit = " ".join(str(board.get(k) or "") for k in ("home", "score", "away")).strip()
        if bit:
            parts.append(bit)
    return parts[0] if parts else "none"


def _line(value, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        text = text[:limit - 1].rstrip(" ,.;:-") + "…"
    return text


def _open_recap(project) -> bool:
    """Recap, so a title, caption or score is in the export. True when this call turned it on."""
    if project.settings.get("template") in ("recap", "instagram"):
        return False
    with project.lock:
        project.settings["template"] = "recap"
        project.save()
    return True


def _save_text(project, key: str, text: str) -> None:
    with project.lock:
        project.settings[key] = text
        project.save()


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
            if project.settings.get("template") == "instagram":
                if layout != "portrait":
                    raise ProjectError("Instagram uses portrait. Choose Cut or Recap to change shape.")
                return {"op": "layout", "layout": layout}, False
            project.settings["layout"] = layout
            project.save()
        return {"op": "layout", "layout": layout}, False
    if op == "template":
        template = str(edit.get("template") or "")
        if template not in ("recap", "plain", "instagram"):
            raise ProjectError("Choose Cut, Recap or Instagram.")
        _save_text(project, "template", template)
        return {"op": "template", "template": template}, False
    if op == "title":
        if "text" not in edit:
            raise ProjectError("Say the opening title.")
        text = _line(edit.get("text"), writer.TITLE_LIMIT)
        opened = _open_recap(project)
        _save_text(project, "title", text)
        return {"op": "title", "text": text, "opened_recap": opened}, False
    if op == "end":
        if "text" not in edit:
            raise ProjectError("Say the end card.")
        text = _line(edit.get("text"), writer.END_LIMIT)
        opened = _open_recap(project)
        _save_text(project, "end_card", text)
        return {"op": "end", "text": text, "opened_recap": opened}, False
    if op == "score":
        board = {}
        for key, limit in (("home", 28), ("away", 28), ("score", 12)):
            if key in edit:
                board[key] = _line(edit.get(key), limit)
        if not board:
            raise ProjectError("Say the home team, the away team, or the score.")
        if edit.get("n") is None:
            sources = list(project.sources)
        else:
            _, clip = _clip(edit, found)
            sources = [project.source(clip["source_id"])]
        opened = _open_recap(project)
        with project.lock:
            for src in sources:
                current = dict(src.get("scoreboard") or {})
                current.update(board)
                src["scoreboard"] = current
            project.save()
        return {"op": "score", **board, "opened_recap": opened}, False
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
    if op == "caption":
        n, clip = _clip(edit, found)
        text = _words(edit.get("text"))
        opened = _open_recap(project)
        project.set_caption(clip["id"], text)
        turned_on = _ensure_style(project)
        project.update_clip(clip["id"], effects=[{"id": "fx_text", "type": "text", "on": True, "text": text}])
        return {"op": "caption", "n": n, "id": clip["id"], "text": text, "opened_recap": opened}, turned_on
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
        effect = {"id": "fx_freeze", "type": "freeze", "on": True}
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
    effect = {"id": f"fx_{kind}", "type": kind}
    if isinstance(edit.get("on"), bool):
        effect["on"] = edit["on"]
    if kind == "text" and edit.get("text") is not None:
        effect["text"] = _words(edit.get("text"))
        effect.setdefault("on", True)
    if kind == "zoom":
        aim = str(edit.get("aim") or "").strip()
        if aim:
            effect["target"], _where_name = _resolve_aim(project.source(clip["source_id"]), clip, aim)
            effect.setdefault("on", True)
        if _num(edit, "scale") is not None:
            effect["scale"] = round(min(1.6, max(1.0, _num(edit, "scale"))), 3)
            effect.setdefault("on", True)
    if kind == "speed":
        fresh = project.clip(clip["id"])
        duration = max(0.0, float(fresh["end"]) - float(fresh["start"]))
        for key in ("from", "to"):
            if _num(edit, key) is not None:
                effect[key] = round(min(duration, max(0.0, _num(edit, key))), 3)
                effect.setdefault("on", True)
        if _num(edit, "rate") is not None:
            effect["rate"] = round(min(1.0, max(0.5, _num(edit, "rate"))), 3)
            effect.setdefault("on", True)
        if "from" in effect and "to" in effect and effect["to"] < effect["from"]:
            effect["from"], effect["to"] = effect["to"], effect["from"]
    project.update_clip(clip["id"], effects=[effect])
    return {"op": "effect", "n": n, "id": clip["id"], "type": kind}, turned_on
