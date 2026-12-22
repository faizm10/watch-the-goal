"""Reviewed identities and time-scoped player evidence. No extrapolation across gaps."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from datetime import date

from .tracking import BALL, TEAMS

POSITIONS = (
    "Unspecified",
    "Goalkeeper",
    "Centre-back",
    "Full-back",
    "Wing-back",
    "Defensive midfield",
    "Central midfield",
    "Attacking midfield",
    "Winger",
    "Forward",
)
PLAYER_ACTIONS = ("profile", "join", "bookmark", "unlink", "separate")


def valid_player(roster, pid):
    if not isinstance(pid, str) or pid not in roster or pid == BALL:
        raise ValueError("Select a player.")


def apply(data, edit):
    roster, frames = data["roster"], data["frames"]
    pid, action = edit.get("track"), edit["action"]
    valid_player(roster, pid)
    item = roster[pid]
    saved = data["bookmarks"]
    if action == "profile":
        key, name, number, position, team, played = (
            edit.get(k)
            for k in ("profile", "name", "number", "position", "team", "date")
        )
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError("Invalid profile.")
        if any(r.get("profile") == key and p != pid for p, r in roster.items()):
            raise ValueError(
                "This profile already has a player. Reconnect non-overlapping tracks first."
            )
        if (
            not isinstance(name, str)
            or not 1 <= len(name.strip()) <= 64
            or not name.isprintable()
        ):
            raise ValueError("Provide a player name of up to 64 characters.")
        if not isinstance(number, str) or not re.fullmatch("[0-9]{0,3}", number):
            raise ValueError("Enter up to three jersey digits.")
        if (
            position not in POSITIONS
            or team not in (*TEAMS, None)
            or not isinstance(played, str)
        ):
            raise ValueError("Check the team, position and date.")
        if played:
            date.fromisoformat(played)
        role = "keeper" if position == "Goalkeeper" else "player"
        item.update(
            profile=key,
            name=name.strip(),
            number=number,
            position=position,
            team=team,
            role=role,
            date=played,
            assignment="reviewed",
        )
    elif action == "unlink":
        for attr in ("profile", "name", "number", "position", "date"):
            item.pop(attr, None)
    elif action == "bookmark":
        i = edit["frame"]
        marks = saved.setdefault(pid, [])
        if i in marks:
            marks.remove(i)
        elif pid in frames[i]["points"]:
            marks.append(i)
        else:
            raise ValueError("Save a moment when the player is visible.")
    elif action == "separate":
        other = edit.get("other")
        links = item.get("automatic", [])
        link = next((x for x in links if x["id"] == other), None)
        if not link or other in roster:
            raise ValueError("Choose an automatic link on this player.")
        indices = [
            i
            for i, f in enumerate(frames)
            if f["points"].get(pid, {}).get("fragment") == other
        ]
        if not indices:
            raise ValueError("No linked samples remain here.")
        roster[other] = link["original"]
        links.remove(link)
        for i in indices:
            pts = frames[i]["points"]
            pts[other] = pts.pop(pid)
            pts[other].pop("fragment")
        if pid in saved:
            moved = set(indices).intersection(saved[pid])
            saved[other] = sorted(moved)
            saved[pid] = sorted(set(saved[pid]) - moved)
        return indices
    elif action == "join":
        other = edit.get("other")
        valid_player(roster, other)
        if pid == other or roster[other].get("profile"):
            raise ValueError("Choose another unlinked fragment.")
        if any(pid in f["points"] and other in f["points"] for f in frames):
            raise ValueError(
                "Both tracks occur in the same frame. Correct the overlap or use Swap IDs."
            )
        if not any(other in f["points"] for f in frames):
            raise ValueError("This fragment has no observations.")
        for f in frames:
            pts = f["points"]
            if other in pts:
                pts[pid] = pts.pop(other)
                pts[pid].setdefault("fragment", other)
        item.setdefault("automatic", []).extend(roster[other].get("automatic", []))
        item.setdefault("joined", []).extend(
            [other, *roster.pop(other).get("joined", [])]
        )
        saved[pid] = sorted(set(saved.get(pid, []) + saved.pop(other, [])))


def movement(data, pid):
    """Snapshots at each sample. A null speed is an unmeasured interval."""
    valid_player(data["roster"], pid)
    fps = data["fps"]
    team = data["roster"][pid]["team"]
    moments = []
    by_frame = defaultdict(list)
    for event in data["events"]:
        if event["status"] == "rejected" or pid not in (event["actor"], event["other"]):
            continue
        if event["other"] == pid and event["kind"] in (
            "interception",
            "defensive transition",
        ):
            continue
        by_frame[event["frame"]].append(event)
    roster = data["roster"][pid]
    links = {
        link["original"].get("ocr", {}).get("frame", link["first"]): link
        for link in roster.get("automatic", [])
    }
    marks = set(data.get("bookmarks", {}).get(pid, []))
    series = []
    counts = Counter()
    zones = [0, 0, 0]
    heat = [0] * 180
    peak = distance = 0.0
    run = 0
    off_run = 0
    previous = None
    evidence = {}
    for i, f in enumerate(data["frames"]):
        p = f["points"].get(pid)
        seen = p is not None and p["state"] in ("observed", "reviewed")
        mapped = seen and f["mapped"] and "x" in p
        speed = p.get("speed") if mapped else None
        if seen:
            counts["seen"] += 1
            evidence.setdefault("seen", i)
            if p["state"] == "reviewed":
                counts["reviewed"] += 1
        if speed is not None:
            counts["steps"] += 1
            distance += speed / fps
            if speed > peak or counts["steps"] == 1:
                peak = speed
                evidence["peak"] = i
            run = run + 1 if speed >= 7 else 0
            if run == math.ceil(0.6 * fps):
                counts["sprints"] += 1
                moments.append(dict(frame=i, label="Sprint", status="tracked"))
        else:
            run = 0
        if mapped:
            counts["mapped"] += 1
            col = max(0, min(17, int(p["x"] * 18 / 105)))
            row = max(0, min(9, int(p["y"] * 10 / 68)))
            heat[row * 18 + col] += 1
            zones[col // 6] += 1
            owner = f["owner"]
            opposition = (
                team in TEAMS
                and owner
                and any(
                    data["roster"][q]["team"] in TEAMS
                    and data["roster"][q]["team"] != team
                    and "x" in pt
                    for q, pt in f["points"].items()
                )
            )
            if owner and team in TEAMS:
                counts["known"] += 1
                if opposition:
                    counts["contested"] += 1
                if data["directions"].get(str(f["segment"])):
                    counts["directional"] += 1
            if owner == pid:
                counts["control"] += 1
                evidence.setdefault("control", i)
                if previous != pid or speed is None:
                    counts["spells"] += 1
                    moments.append(dict(frame=i, label="On ball", status="estimated"))
            if pid in f["pressure"]:
                counts["press"] += 1
                evidence.setdefault("press", i)
            # Count only sampled teammate possession with opposition visible.
            if opposition and owner != pid and data["roster"][owner]["team"] == team:
                counts["off"] += 1
                available = pid in f["options"]
                counts["open"] += int(available)
                evidence.setdefault("open" if available else "closed", i)
                if available and speed is not None and speed >= 3:
                    off_run += 1
                    if off_run == math.ceil(0.4 * fps):
                        counts["runs"] += 1
                        evidence.setdefault("run", i)
                        moments.append(
                            dict(frame=i, label="Support run", status="estimated")
                        )
                else:
                    off_run = 0
            else:
                off_run = 0
            previous = owner
        else:
            previous = None
            off_run = 0
        for event in by_frame[i]:
            kind = event["kind"]
            if event["other"] == pid:
                kind = "recovery" if kind == "turnover" else "received"
            counts[kind] += 1
            evidence.setdefault(kind, i)
            if event["status"] == "confirmed":
                counts["confirmed " + kind] += 1
            moments.append(
                dict(frame=i, label=kind.capitalize(), status=event["status"])
            )
        if i in links:
            link = links[i]
            moments.append(
                dict(frame=i, label="Rejoined " + link["id"], status="estimated")
            )
        if roster.get("ocr", {}).get("frame") == i:
            moments.append(
                dict(
                    frame=i,
                    label="Jersey #" + roster["ocr"]["value"],
                    status="estimated",
                )
            )
        if i in marks:
            moments.append(dict(frame=i, label="Saved highlight", status="saved"))
        series.append(
            dict(
                counts=dict(counts),
                zones=zones.copy(),
                distance=round(distance, 3) if counts["steps"] else None,
                peak=peak if counts["steps"] else None,
            )
        )
    return dict(series=series, moments=moments, heat=heat, evidence=evidence)


def summary(data, pid):
    result = movement(data, pid)
    return dict(
        id=data["id"],
        track=pid,
        source=data["source"]["name"],
        start=data["source"]["start"],
        player=data["roster"][pid],
        fps=data["fps"],
        samples=len(data["frames"]),
        totals=result["series"][-1],
        heat=result["heat"],
        evidence=result["evidence"],
        bookmarks=data.get("bookmarks", {}).get(pid, []),
    )


def coach(data, pid, index, question, planner=None):
    """The optional model chooses a topic. All wording and evidence come from measured rows."""
    valid_player(data["roster"], pid)
    if type(index) != int or not 0 <= index < len(data["frames"]):
        raise ValueError("Invalid playhead.")
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
        raise ValueError("Ask a question of 1–500 characters.")
    topics = (
        "summary",
        "positioning",
        "options",
        "movement",
        "turnovers",
        "defending",
        "training",
        "unsupported",
    )
    q = question.lower()
    topic = next(
        (
            key
            for key, pattern in [
                ("turnovers", "lost|lose|turnover"),
                ("defending", "defen|intercept|recover"),
                ("training", "work on|train|practice|next match"),
                ("positioning", "position|spacing"),
                ("options", "option|pass|available"),
                ("movement", "movement|off.ball|runs"),
                ("summary", "perform|summary|how did|overview"),
            ]
            if re.search(pattern, q)
        ),
        "unsupported",
    )
    provider = "Offline rules"
    if planner:
        schema = dict(
            type="object",
            properties={"tool": {"type": "string", "enum": list(topics)}},
            required=["tool"],
            additionalProperties=False,
        )
        try:
            result = planner.plan(question, schema)
            if (
                not isinstance(result, dict)
                or set(result) != {"tool"}
                or result["tool"] not in topics
            ):
                raise ValueError
            if topic != "unsupported" and result["tool"] != topic:
                raise ValueError
            topic = result["tool"]
            provider = "Ollama · " + getattr(planner, "model", "local")
        except (ValueError, TypeError, OSError, KeyError):
            provider = "Offline rules · model unavailable or ambiguous"
    scope = {**data, "frames": data["frames"][: index + 1]}
    result = movement(scope, pid)
    total = result["series"][-1]
    c = Counter(total["counts"])
    evidence = result["evidence"]
    fps = data["fps"]
    links = []

    def cite(i, text):
        links.append(dict(frame=i, t=data["frames"][i]["t"], label=text, track=pid))

    if topic == "summary" and c["steps"]:
        cite(
            evidence["peak"],
            f"{total['distance']:.1f} m over {c['steps'] / fps:.2f} measured seconds. Peak {total['peak']:.1f} m/s here. Review the run and your next action.",
        )
    if topic in ("turnovers", "training", "summary"):
        losses = [
            e
            for e in data["events"]
            if e["kind"] == "turnover"
            and e["actor"] == pid
            and e["status"] != "rejected"
            and e["frame"] <= index
        ]
        for j, event in enumerate(losses[: 5 if topic == "turnovers" else 1]):
            i = event["frame"]
            recipient = event["other"]
            detail = f" Control switched to {recipient}." if recipient else ""
            ball = data["frames"][i]["points"].get(BALL, {})
            if "x" in ball:
                detail += f" Ball at ({ball['x']:.1f}, {ball['y']:.1f}) m."
            if topic == "training":
                detail += " In a three-player passing drill, check both shoulders before receiving and take your first touch towards a free outlet."
            elif not j:
                detail += " Review your preceding touch and practise scanning for an outlet before receiving."
            cite(i, f"{event['status'].capitalize()} loss of control." + detail)
    if (
        topic in ("options", "movement", "positioning", "training", "summary")
        and c["off"]
    ):
        if c["open"] and topic in ("options", "summary", "movement"):
            cite(
                evidence["open"],
                f"Met the option rule for {c['open'] / fps:.2f} of {c['off'] / fps:.2f} s of visible teammate control ({100 * c['open'] / c['off']:.0f}%). Check the passing lane before repeating this angle.",
            )
        if topic in ("positioning", "training") or (
            "closed" in evidence and topic != "summary"
        ):
            i = evidence.get("closed", evidence.get("open"))
            f = data["frames"][i]
            p, b = f["points"][pid], f["points"][f["owner"]]
            dist = math.hypot(p["x"] - b["x"], p["y"] - b["y"])
            side = data["roster"][pid]["team"]
            nearest = min(
                math.hypot(p["x"] - q["x"], p["y"] - q["y"])
                for key, q in f["points"].items()
                if "x" in q
                and data["roster"][key]["team"] in TEAMS
                and data["roster"][key]["team"] != side
            )
            if topic == "training":
                tip = "Practise a pass-and-move triangle. After releasing the ball, change angle until your teammate has a return lane."
            elif "closed" not in evidence:
                tip = "You met the spacing rule here. Check whether the passing lane stayed clear as the carrier turned."
            elif dist > 25:
                tip = (
                    "If your role permits, try dropping closer to support the carrier."
                )
            elif dist < 3:
                tip = "Try widening the angle to avoid crowding the carrier."
            else:
                tip = (
                    "Try a short double movement to create separation from your marker."
                )
            cite(
                i,
                f"{dist:.1f} m from {f['owner']}, nearest visible opponent {nearest:.1f} m away. {tip}",
            )
        if "run" in evidence and topic in ("movement", "summary"):
            cite(
                evidence["run"],
                f"Estimated support runs at ≥3 m/s while open for ≥0.4 s — {c['runs']}. Review the timing of this run against the ball carrier’s turn.",
            )
    if topic in ("defending", "summary", "training"):
        for k in ("interception", "recovery", "press"):
            if k in evidence:
                text = (
                    f"{c[k]} {k} event" + ("s" if c[k] != 1 else "")
                    if k != "press"
                    else f"{c[k] / fps:.1f} s within 3 m of the opposing carrier"
                )
                tip = (
                    "Rehearse closing the carrier on a curve to block a forward pass in a two-on-two drill."
                    if topic == "training"
                    else "Check whether your approach also screened the forward pass."
                )
                cite(evidence[k], f"Tracking suggests {text}. {tip}")
                if topic == "training":
                    break
    if topic == "training" and not links and c["steps"]:
        cite(
            evidence["peak"],
            f"Peak tracked speed here was {total['peak']:.1f} m/s. Review your next action and practise receiving after a change of pace.",
        )
    return dict(
        provider=provider,
        topic=topic,
        links=links,
        answer=f"{c['seen'] / fps:.1f} s tracked through this point. "
        + (
            "These are review prompts. Proximity cannot prove a clear lane or tactical intent."
            if links
            else "No supporting observations for that question here. Check coverage, calibration and the time selected."
        ),
        note="Options require a teammate in control, 3–25 m range and ≥3 m separation from visible opponents. No full-match projection.",
    )
