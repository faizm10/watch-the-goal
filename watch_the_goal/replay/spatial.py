"""Spatial queries use observed outfield positions and explicit attack direction."""


def outfield(data, frame, side):
    roster = data["roster"]
    return [
        (pid, p)
        for pid, p in frame["points"].items()
        if "x" in p and roster[pid]["team"] == side and roster[pid]["role"] == "player"
    ]


def gaps(data, side):
    best = None
    for i, f in enumerate(data["frames"]):
        sign = data["directions"].get(str(f["segment"]), 0) * (
            1 if side == "home" else -1
        )
        defenders = outfield(data, f, side)
        if not sign or len(defenders) < 7:
            continue
        back = sorted(defenders, key=lambda item: sign * item[1]["x"])[:4]
        back.sort(key=lambda item: item[1]["y"])
        for (a, p), (b, q) in zip(back, back[1:]):
            gap = q["y"] - p["y"]
            if best is None or gap > best[0]:
                best = (gap, i, a, b)
    return best


def overloads(data, side, flank):
    """Episodes of at least one second. Demand broad coverage on both sides."""
    opponent = "away" if side == "home" else "home"
    runs = []
    streak = 0
    for i, f in enumerate(data["frames"]):
        sign = data["directions"].get(str(f["segment"]), 0) * (
            1 if side == "home" else -1
        )
        if i and data["frames"][i - 1]["segment"] != f["segment"]:
            streak = 0
        mine, theirs = (outfield(data, f, s) for s in (side, opponent))
        if not sign or min(len(mine), len(theirs)) < 8:
            streak = 0
            continue

        def count(players):
            return sum(
                (p["x"] - 52.5) * sign < 0
                and (p["y"] - 34) * sign * (1 if flank == "left" else -1) < -11.33
                for _, p in players
            )

        attackers, defenders = count(theirs), count(mine)
        streak = streak + 1 if attackers >= 2 and attackers > defenders else 0
        if streak == data["fps"]:
            runs.append((i, attackers, defenders))
    return runs


def dangerous(data, event):
    frame = data["frames"][event["frame"]]
    sign = data["directions"].get(str(frame["segment"]), 0)
    p = frame["points"].get("ball")
    if (
        not sign
        or not p
        or "x" not in p
        or p["state"] == "interpolated"
        or not event["team"]
    ):
        return False
    return (p["x"] - 52.5) * sign * (1 if event["team"] == "home" else -1) < -17.5
