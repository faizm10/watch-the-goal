"""Tool planner only. No generated text or numbers enter the evidence response."""

import json
import os
import re
import urllib.request
from typing import Protocol

from . import spatial
from .analytics import KINDS
from .tracking import TEAMS

TOOLS = (
    "summary",
    "trajectory",
    "shape",
    "pressure",
    "options",
    "distance",
    "timeline",
    "gaps",
    "overloads",
    "unsupported",
)


class Planner(Protocol):
    def plan(self, question: str, schema: dict) -> dict: ...


class Ollama:
    def __init__(self):
        self.model = os.environ.get("WTG_ANALYST_MODEL", "qwen3.5:4b")

    def plan(self, question, schema):
        payload = dict(
            model=self.model,
            stream=False,
            think=False,
            format=schema,
            options={"temperature": 0, "num_predict": 128},
            messages=[
                dict(
                    role="system",
                    content=(
                        "Choose the player coaching tool matching the question. Use summary for performance, options for passing availability, movement for off-ball runs, turnovers for losses, defending for defensive contribution, training for practice priorities, positioning for spacing. Choose unsupported for unrelated questions."
                        if "training" in schema["properties"]["tool"]["enum"]
                        else "Choose one football query tool. trajectory for an individual track. "
                        "shape for team width. timeline for an event search. options for passing opportunities. "
                        "distance for who ran farthest or covered most ground, pressure for closely marked players, "
                        "options for teammates available, summary for possession totals. "
                        "gaps for defensive gaps, overloads for overloaded flanks. "
                        "Choose unsupported for causes, opinions, other time windows or unrelated questions."
                    ),
                ),
                dict(role="user", content=question),
            ],
        )
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/chat",
            json.dumps(payload).encode(),
            {"Content-Type": "application/json"},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=45) as response:
            return json.loads(json.load(response)["message"]["content"])


def offline(question, tracks):
    q = question.lower()
    pid = next((p for p in tracks if re.search(rf"\b{p.lower()}\b", q)), None)
    team = next((s for s in TEAMS if s in q), None)
    kind = next((k for k in KINDS if k in q), None)
    if "lost possession" in q or "lose possession" in q:
        kind = "turnover"
    if re.search(r"\b(why|half)\b", q):
        tool = "unsupported"
    elif "gap" in q:
        tool = "gaps"
    elif "overload" in q or "flank" in q:
        tool = "overloads"
    elif "pressure" in q and not re.search("when|moments|show", q):
        tool = "pressure"
    elif re.search("option|opportunit", q):
        tool = "options"
    elif kind or "event" in q:
        tool = "timeline"
    elif "width" in q or "shape" in q or "wide" in q:
        tool = "shape"
    elif pid:
        tool = "trajectory"
    elif re.search("distance|furthest|farthest|most ground", q):
        tool = "distance"
    elif re.search("summary|summari|possession|overview", q):
        tool = "summary"
    else:
        tool = "unsupported"
    return dict(
        tool=tool, track=pid, team=team, kind=kind if tool == "timeline" else None
    )


def ask(data, question, planner: Planner | None = None):
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
        raise ValueError("Ask a question of 1–500 characters.")
    stats, roster, frames = data["stats"], data["roster"], data["frames"]
    schema = dict(
        type="object",
        properties={"tool": {"type": "string", "enum": list(TOOLS)}},
        required=["tool"],
        additionalProperties=False,
    )
    provider = "Offline rules"
    plan = offline(question, stats)
    if planner and not re.search(r"\b(why|half)\b", question.lower()):
        try:
            out = planner.plan(question, schema)
            if (
                not isinstance(out, dict)
                or set(out) != {"tool"}
                or out["tool"] not in TOOLS
            ):
                raise ValueError
            # Names, scopes and timestamps are never chosen by the model.
            if plan["kind"] and out["tool"] != "timeline":
                raise ValueError
            if out["tool"] == "trajectory" and not plan["track"]:
                raise ValueError
            plan["tool"] = out["tool"]
            provider = (
                "Ollama · " + planner.model if isinstance(planner, Ollama) else "Model"
            )
        except (OSError, ValueError, KeyError, TypeError):
            provider = "Offline rules · local model unavailable or invalid plan"
    tool, pid, team, kind = (plan[k] for k in ("tool", "track", "team", "kind"))
    fps = data["fps"]
    links = []

    def link(i, label, track=None):
        links.append(dict(frame=i, t=frames[i]["t"], label=label, track=track))

    answer = "I can check distance, pressure, passing options, team width, events or possession in this window. I can’t establish causes."
    if not any(f["mapped"] for f in frames):
        answer = "Calibrate this camera shot first. Image positions alone cannot measure match distances."
    elif tool == "gaps":
        side = team or "home"
        best = spatial.gaps(data, side)
        answer = "Need direction and seven visible outfield players."
        if best:
            gap, i, a, b = best
            answer = (
                f"{side.title()}’s largest lateral gap between adjacent players among the deepest four "
                f"was {gap:.1f} m between {a} and {b}. The gap alone cannot establish responsibility."
            )
            link(i, "Check the line", a)
    elif tool == "overloads":
        side = team or "home"
        flank = "right" if "right" in question.lower() else "left"
        runs = spatial.overloads(data, side, flank)
        answer = (
            f"Possible overloads on {side.title()}’s {flank} · {len(runs)}. The threshold is two or more opponents outnumbering "
            "defenders for 1 s in the outer third of the defensive half. Requires direction and eight "
            "outfield players per side. Missing coverage can hide runs."
        )
        for i, a, b in runs[:5]:
            link(i, f"{a} vs {b}")
    elif tool == "summary":
        h, a = [data["possession"].get(s, 0) for s in TEAMS]
        answer = (
            f"Estimated control · Home {h / fps:.1f} s, Away {a / fps:.1f} s. "
            f"Unassigned {(len(frames) - h - a) / fps:.1f} s. Nearest player within 2 m of the ball."
        )
        for s in TEAMS:
            first = next(
                (
                    i
                    for i, f in enumerate(frames)
                    if f["owner"] and roster[f["owner"]]["team"] == s
                ),
                None,
            )
            if first is not None:
                link(first, s.title() + " control")
    elif tool == "timeline":
        danger = "danger" in question.lower() and kind == "turnover"
        if danger or "our " in question.lower() or " we " in question.lower():
            team = team or "home"
        found = [
            e
            for e in data["events"]
            if e["status"] != "rejected"
            and (not danger or spatial.dangerous(data, e))
            and (not kind or e["kind"] == kind)
            and (not team or e["team"] == team)
            and (not pid or pid in (e["actor"], e["other"]))
        ]
        answer = f"Matching events in this window · {len(found)}." + (
            " First five shown." if len(found) > 5 else ""
        )
        if team:
            answer += " " + team.title() + " only."
        if danger:
            answer += " Danger means the defensive third with known direction."
        for e in found[:5]:
            link(e["frame"], e["kind"] + " · " + e["status"], e["actor"])
    elif tool == "shape":
        answer = "Maximum visible outfield width (at least three players)."
        for s in [team] if team else TEAMS:
            values = [
                (f["shape"][s]["width"], i)
                for i, f in enumerate(frames)
                if s in f["shape"]
            ]
            if values:
                width, i = max(values)
                link(i, f"{s.title()} · {width:.1f} m")
            else:
                answer += " Insufficient coverage for " + s + "."
    elif tool in ("pressure", "options", "distance", "trajectory"):
        metric = "distance" if tool == "trajectory" else tool
        players = [
            p
            for p, s in stats.items()
            if s["steps"]
            and (not pid or p == pid)
            and roster[p]["role"] != "referee"
            and (not team or roster[p]["team"] == team)
        ]
        answer = "Insufficient observed samples for this query."
        if players and (tool != "trajectory" or pid):
            top = max(players, key=lambda p: stats[p][metric])
            s = stats[top]
            if metric == "distance":
                answer = (
                    f"{top} covered {s['distance']:.1f} m over {s['steps'] / fps:.1f} measured seconds. "
                    f"Peak {s['peak']:.1f} m/s. {s['sprints']} sprint runs."
                )
                link(s["peak_frame"], "Peak speed", top)
            elif s[metric]:
                i = next(
                    i for i, f in enumerate(frames) if f["owner"] == top and f[metric]
                )
                if metric == "pressure":
                    answer = f"{top} had an opponent within 3 m during {s[metric] / fps:.1f} s of estimated control."
                else:
                    answer = f"{top} accumulated {s[metric] / fps:.1f} teammate-seconds of passing options (3–25 m away, no opponent within 3 m of receiver)."
                link(i, "First instance", top)
    return dict(
        provider=provider,
        plan=plan,
        answer=answer,
        links=links,
        note="Window only. Gaps and interpolated positions excluded. Team, calibration and ownership errors can change these estimates.",
    )
