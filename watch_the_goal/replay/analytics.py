"""Derive the entire report and evidence timeline from the same reviewed samples."""

import math
from collections import Counter, defaultdict

import cv2
import numpy as np

from . import players
from .camera import mappings
from .tracking import BALL, TEAMS

KINDS = (
    "pass",
    "incomplete pass",
    "touch",
    "turnover",
    "interception",
    "pressure",
    "carry",
    "chance",
    "shot",
    "possible goal",
    "counterattack",
    "defensive transition",
    "goal",
)


def coordinates(p):
    return p["x"], p["y"]


def distance(a, b):
    return math.dist(coordinates(a), coordinates(b))


def homography(pairs):
    if (
        not isinstance(pairs, list)
        or len(pairs) != 4
        or any(
            not isinstance(row, list)
            or len(row) != 4
            or any(type(x) not in (int, float) or not 0 <= x <= 1 for x in row)
            for row in pairs
        )
    ):
        raise ValueError("Choose four video and pitch point pairs.")
    source, target = map(np.ascontiguousarray, np.hsplit(np.float32(pairs), 2))
    for points in (source, target):
        if cv2.contourArea(cv2.convexHull(points)) < 0.008:
            raise ValueError("Spread landmarks farther apart.")
    matrix = cv2.getPerspectiveTransform(source, target * np.float32([105, 68]))
    depth = np.column_stack((source, np.ones(4))) @ matrix[2]
    if abs(np.linalg.det(matrix)) < 1e-5 or depth.max() * depth.min() <= 0:
        raise ValueError("Invalid mapping. Check corresponding points and their order.")
    return matrix


def correct(data, edits):
    frames, roster = data["frames"], data["roster"]
    verdicts = {}
    data["edits"] = edits
    data["bookmarks"] = {}
    for edit in edits:
        if not isinstance(edit, dict):
            raise ValueError("Invalid edit.")
        index = edit.get("frame")
        if type(index) != int or not 0 <= index < len(frames):
            raise ValueError("Select an existing frame.")
        f = frames[index]
        pid = edit.get("track")
        action = edit.get("action")
        if action in players.PLAYER_ACTIONS:
            moved = players.apply(data, edit)
            if action == "separate":
                for (i, _), verdict in verdicts.items():
                    if i in moved and verdict["actor"] == pid:
                        verdict["actor"] = edit["other"]
            if action == "join":
                for verdict in verdicts.values():
                    if verdict["actor"] == edit["other"]:
                        verdict["actor"] = pid
        elif action == "event":
            kind, status = edit.get("kind"), edit.get("status")
            if kind not in KINDS or status not in ("confirmed", "rejected"):
                raise ValueError("Unknown event type or verdict.")
            actor = edit.get("actor")
            if actor is not None:
                players.valid_player(roster, actor)
            if kind in ("pass", "incomplete pass") and status == "confirmed":
                opposing = "pass" if kind == "incomplete pass" else "incomplete pass"
                if verdicts.get((index, opposing), {}).get("status") == "confirmed":
                    raise ValueError("Reject the other pass outcome here first.")
            verdicts[index, kind] = {"status": status, "actor": actor}
        elif action == "map" and "model" in data["source"]:
            matrix = homography(edit.get("pairs"))
            direction = edit.get("direction")
            if direction not in ("left", "right", "unknown"):
                raise ValueError("Choose the Home attacking direction.")
            data["directions"][str(f["segment"])] = {
                "left": -1,
                "right": 1,
                "unknown": 0,
            }[direction]
            follow = edit.get("follow", False)
            if type(follow) != bool:
                raise ValueError("Invalid motion setting.")
            if follow:
                # Replacing a static fit must not leave its old metres outside the flow window.
                for row in frames:
                    if row["segment"] == f["segment"] and row.get("mapping") == "fixed":
                        row["mapped"] = False
                        row.pop("mapping")
                        for p in row["points"].values():
                            if "u" in p and p["state"] != "reviewed":
                                p.pop("x", None)
                                p.pop("y", None)
            for row, matrix in mappings(frames, index, matrix, follow):
                row["mapped"] = True
                row["mapping"] = (
                    ("propagated" if row is not f else "reviewed")
                    if follow
                    else "fixed"
                )
                for p in row["points"].values():
                    if "u" not in p or p["state"] == "reviewed":
                        continue  # reviewed pitch coordinates are already in metres
                    x, y, z = matrix @ [p["u"], p["v"], 1]
                    p.pop("x", None)
                    p.pop("y", None)
                    if abs(z) > 1e-7 and -3 <= x / z <= 108 and -3 <= y / z <= 71:
                        p.update(x=round(float(x / z), 3), y=round(float(y / z), 3))
        elif not isinstance(pid, str) or pid not in roster:
            raise ValueError("Choose a track.")
        elif action == "assign" and pid != BALL:
            role, team = edit.get("role"), edit.get("team")
            if role not in ("player", "keeper", "referee") or team not in (
                *TEAMS,
                None,
            ):
                raise ValueError("Invalid team or role.")
            roster[pid].update(
                role=role,
                team=None if role == "referee" else team,
                assignment="reviewed",
            )
        elif action == "swap" and pid != BALL and isinstance(edit.get("other"), str):
            other = edit["other"]
            if other not in roster or other in (pid, BALL):
                raise ValueError("Choose a second player.")
            for row in frames[index:]:
                if row["segment"] != f["segment"]:
                    break
                pts = row["points"]
                a, b = pts.pop(pid, None), pts.pop(other, None)
                if a:
                    pts[other] = a
                if b:
                    pts[pid] = b
        elif action == "remove":
            f["points"].pop(pid, None)
        elif action == "place" and f["mapped"]:
            x, y = edit.get("x"), edit.get("y")
            if (
                type(x) not in (int, float)
                or type(y) not in (int, float)
                or not (0 <= x <= 105 and 0 <= y <= 68)
            ):
                raise ValueError("Choose a position inside the pitch.")
            original = f["points"].get(pid, {})
            f["points"][pid] = {
                k: original[k] for k in ("u", "v", "box", "fragment") if k in original
            }
            f["points"][pid].update(x=x, y=y, state="reviewed", confidence=None)
        else:
            raise ValueError("Unsupported correction.")
    return verdicts


def fill_ball(frames, removed):
    last = None
    for i, f in enumerate(frames):
        p = f["points"].get(BALL)
        if not p or "x" not in p or p["state"] != "observed":
            if p:
                last = None
            continue
        if (
            last is not None
            and i > last + 1
            and frames[last]["segment"] == f["segment"]
        ):
            dt = f["t"] - frames[last]["t"]
            a = frames[last]["points"][BALL]
            if (
                dt <= 0.401
                and distance(a, p) <= 40 * dt
                and removed.isdisjoint(range(last + 1, i))
            ):
                for j in range(last + 1, i):
                    ratio = (j - last) / (i - last)
                    xy = {k: a[k] + ratio * (p[k] - a[k]) for k in ("x", "y")}
                    frames[j]["points"][BALL] = dict(
                        **xy, state="interpolated", confidence=None
                    )
        last = i


def infer_roles(frames, roster, directions):
    """Conservative role suggestions in calibrated shots, overridden by manual labels."""
    tracks = defaultdict(list)
    for f in frames:
        for pid, p in f["points"].items():
            if f["mapped"] and pid != BALL and "x" in p:
                tracks[pid].append((p, f["segment"]))
    keepers = {}
    for pid, rows in tracks.items():
        r = roster[pid]
        if len(rows) < 10 or r.get("assignment") == "reviewed":
            continue
        segment = rows[0][1]
        direction = directions.get(str(segment), 0)
        x, y = np.median([coordinates(p) for p, _ in rows], axis=0)
        if direction and min(x, 105 - x) <= 9 and abs(y - 34) < 11:
            side = "home" if (x < 52.5) == (direction > 0) else "away"
            key = segment, side
            if key not in keepers or len(rows) > keepers[key][0]:
                keepers[key] = (len(rows), pid)
        elif 25 < x < 80 and 12 < y < 56 and r.get("kit_outlier"):
            r.update(team=None, role="referee", assignment="inferred")
    for (_, side), (_, pid) in keepers.items():
        roster[pid].update(role="keeper", team=side, assignment="inferred")


def space(points, roster, owner, direction):
    shape = {}
    for side in TEAMS:
        players = [
            p
            for pid, p in points.items()
            if roster[pid]["team"] == side and roster[pid]["role"] == "player"
        ]
        if len(players) < 3:
            continue
        sign = direction if side == "home" else -direction
        xs = sorted([p["x"] for p in players], reverse=sign < 0)
        ys = [p["y"] for p in players]
        depth = abs(xs[-1] - xs[0])
        width = max(ys) - min(ys)
        shape[side] = dict(
            width=round(width, 1),
            depth=round(depth, 1),
            area=round(width * depth),
            line=round(sum(xs[:3]) / 3, 1) if sign else None,
            bands=[
                sum(int(min(2, 3 * abs(x - xs[0]) / max(0.1, depth))) == b for x in xs)
                for b in range(3)
            ]
            if sign
            else None,
        )
    if not owner:
        return shape, [], []
    team = roster[owner]["team"]
    opponents = [
        pid
        for pid in points
        if roster[pid]["team"] in TEAMS and roster[pid]["team"] != team
    ]
    pressure = [pid for pid in opponents if distance(points[pid], points[owner]) <= 3]
    options = [
        pid
        for pid, p in points.items()
        if roster[pid]["team"] == team
        and 3 <= distance(points[owner], p) <= 25
        and opponents
        and all(distance(p, points[q]) >= 3 for q in opponents)
    ]
    return shape, pressure, options


def infer_events(data):
    frames, roster = data["frames"], data["roster"]
    events = []
    previous = last_ball = run = turn = None
    cooldown = {}

    def emit(kind, reason, actor, other=None, delay=0):
        key = kind, actor
        if t - cooldown.get(key, -100) < delay:
            return
        cooldown[key] = t
        events.append(
            dict(
                frame=i,
                t=t,
                kind=kind,
                actor=actor,
                other=other,
                team=roster[actor]["team"],
                reason=reason,
                status="estimated",
            )
        )

    for i, f in enumerate(frames):
        t = f["t"]
        ball = f["points"].get(BALL)
        if (
            (i and frames[i - 1]["segment"] != f["segment"])
            or not ball
            or "x" not in ball
            or ball["state"] == "interpolated"
        ):
            previous = last_ball = run = turn = None
            if not f["owner"]:
                continue
        owner = f["owner"]
        direction = data["directions"].get(str(f["segment"]), 0)
        if previous and t - previous[0] > 2:
            previous = run = None
        if last_ball and distance(ball, last_ball) * data["fps"] > 45:
            # A discontinuity is not evidence of a pass or shot.
            previous = run = turn = None
        if previous and last_ball and direction:
            actor = previous[1]
            sign = direction if roster[actor]["team"] == "home" else -direction
            speed = (ball["x"] - last_ball["x"]) * sign * data["fps"]
            goal = 105 if sign > 0 else 0
            if (
                12 < speed < 42
                and abs(goal - ball["x"]) < 22
                and abs(34 - ball["y"]) < 12
            ):
                emit("shot", "Fast forward ball within 22 m of goal", actor, delay=2)
            if (goal - last_ball["x"]) * sign > 0 >= (goal - ball["x"]) * sign and abs(
                34 - ball["y"]
            ) <= 3.66:
                emit(
                    "possible goal",
                    "2D goal-line crossing. Height unknown",
                    actor,
                    delay=2,
                )
        last_ball = ball
        if not owner:
            run = None
            continue
        team = roster[owner]["team"]
        sign = direction if team == "home" else -direction
        if previous and owner != previous[1]:
            actor = previous[1]
            travel = distance(ball, previous[2])
            if team == roster[actor]["team"]:
                if travel >= 2:
                    emit(
                        "pass",
                        f"Same team gained control after {travel:.1f} m",
                        actor,
                        owner,
                    )
            else:
                emit("turnover", "Opponent gained control within 2 s", actor, owner)
                turn = (t, team, ball["x"])
                if travel >= 4:
                    emit(
                        "interception",
                        "Opponent received after ≥4 m ball travel",
                        owner,
                        actor,
                    )
                emit(
                    "defensive transition",
                    "Possession changed sides",
                    actor,
                    owner,
                    delay=4,
                )
        if not run or run[0] != owner:
            run = owner, ball["x"]
        if (ball["x"] - run[1]) * sign >= 8:
            emit("carry", "Same owner advanced ≥8 m", owner)
            run = owner, ball["x"]
        if (
            turn
            and team == turn[1]
            and t - turn[0] <= 8
            and (ball["x"] - turn[2]) * sign >= 15
        ):
            emit("counterattack", "Advanced ≥15 m within 8 s of a regain", owner)
            turn = None
        if sign and (ball["x"] - 52.5) * sign > 36 and abs(ball["y"] - 34) < 12:
            emit("chance", "Central possession inside 16.5 m", owner, delay=5)
        if len(f["pressure"]) >= 2:
            emit("pressure", "Two or more opponents within 3 m", owner, delay=3)
        previous = t, owner, ball
    return events


def analyse(data, edits):
    verdicts = correct(data, edits)
    frames, roster, fps = data["frames"], data["roster"], data["fps"]
    removed = {
        e["frame"] for e in edits if e["action"] == "remove" and e.get("track") == BALL
    }
    fill_ball(frames, removed)
    if "model" in data["source"]:
        infer_roles(frames, roster, data["directions"])
    totals = {
        pid: dict(
            distance=0.0,
            peak=0.0,
            sprints=0,
            samples=0,
            steps=0,
            pressure=0,
            options=0,
            peak_frame=0,
        )
        for pid in roster
        if pid != BALL
    }
    possession = Counter()
    runs = defaultdict(int)
    prev = {}
    for i, f in enumerate(frames):
        if i and frames[i - 1]["segment"] != f["segment"]:
            prev = {}
        pts = {
            pid: p
            for pid, p in f["points"].items()
            if f["mapped"] and "x" in p and p["state"] in ("observed", "reviewed")
        }
        ball = pts.get(BALL)
        near = []
        for pid, p in pts.items():
            if pid == BALL:
                continue
            s = totals[pid]
            s["samples"] += 1
            if ball and roster[pid]["team"] in TEAMS:
                near.append((distance(ball, p), pid))
            speed = (
                distance(p, prev[pid]) * fps
                if pid in prev and prev[pid].get("fragment") == p.get("fragment")
                else None
            )
            if speed is None or speed > 12:
                runs[pid] = 0
                continue
            p["speed"] = speed  # Round only for display, after sprint classification.
            s["steps"] += 1
            s["distance"] += speed / fps
            if s["steps"] == 1 or speed > s["peak"]:
                s.update(peak=speed, peak_frame=i)
            runs[pid] = runs[pid] + 1 if speed >= 7 else 0
            if runs[pid] == math.ceil(fps * 0.6):
                s["sprints"] += 1
        prev = pts
        owner = min(near)[1] if near and min(near)[0] <= 2 else None
        direction = data["directions"].get(str(f["segment"]), 0)
        shape, pressure, options = space(pts, roster, owner, direction)
        f.update(owner=owner, shape=shape, pressure=pressure, options=options)
        if owner:
            possession[roster[owner]["team"]] += 1
            totals[owner]["pressure"] += int(bool(pressure))
            totals[owner]["options"] += len(options)
    events = infer_events(data)
    for e in events:
        verdict = verdicts.pop((e["frame"], e["kind"]), None)
        if verdict:
            e["status"] = verdict["status"]
            if verdict["actor"] and verdict["actor"] != e["actor"]:
                actor = verdict["actor"]
                e.update(
                    actor=actor,
                    other=None,
                    team=roster[actor]["team"],
                    reason="Manual review",
                )
    for (index, kind), verdict in verdicts.items():
        actor = verdict["actor"]
        events.append(
            dict(
                frame=index,
                t=frames[index]["t"],
                kind=kind,
                actor=actor,
                team=roster[actor]["team"] if actor else None,
                other=None,
                status=verdict["status"],
                reason="Manual review",
            )
        )
    data.update(
        events=sorted(events, key=lambda e: e["frame"]),
        stats=totals,
        possession=dict(possession),
    )
    return data
