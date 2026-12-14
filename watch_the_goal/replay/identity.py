"""Conservative, reversible match-local re-identification from tracklet evidence."""

import math
from collections import Counter, defaultdict, deque
from dataclasses import dataclass

import numpy as np

from .tracking import BALL


def number(rows):
    votes = [(i, *p["reading"]) for i, p in rows if "reading" in p]
    if not votes:
        return None
    counts = Counter(n for i, n, s in votes)
    n, count = counts.most_common(1)[0]
    best = max((s, i) for i, k, s in votes if k == n)
    if count < (3 if len(n) == 1 else 2) or count / len(votes) < 0.75 or best[0] < 0.95:
        return None
    return dict(value=n, votes=count, total=len(votes), frame=best[1])


@dataclass
class Track:
    pid: str
    first: int
    last: int
    look: np.ndarray
    shirt: dict | None
    size: int

    @property
    def value(self):
        return self.shirt["value"] if self.shirt else None


def appearance(a, b):
    # Mean absolute Lab differences in each garment, weighted toward the shirt.
    if math.dist(a.look[4:6], b.look[4:6]) > 20:
        return math.inf
    shirt, shorts, socks = np.abs(a.look - b.look).reshape(3, 9).mean(axis=1)
    return 0.55 * shirt + 0.28 * shorts + 0.17 * socks


def reconnect(frames, roster, fps):
    """Group only disjoint tracklets. Retain each original ID for review and separation."""
    samples = defaultdict(list)
    for i, f in enumerate(frames):
        for pid, p in f["points"].items():
            if pid != BALL:
                samples[pid].append((i, p))
    tracks = {}
    for pid, rows in samples.items():
        shirt = number(rows)
        if shirt:
            roster[pid]["ocr"] = shirt
        look = np.median([p.pop("look") for _, p in rows], axis=0)
        tracks[pid] = Track(pid, rows[0][0], rows[-1][0], look, shirt, len(rows))

    # A duplicated number seen simultaneously on similar kits is ambiguous
    # for the entire match. Do not let processing order break this tie.
    numbered = defaultdict(list)
    conflicts = set()
    for a in tracks.values():
        if a.value:
            for b in numbered[a.value]:
                if a.first <= b.last and appearance(a, b) < 15:
                    conflicts.update((a.pid, b.pid))
            numbered[a.value].append(a)
    for pid in conflicts:
        roster[pid]["ocr"]["ambiguous"] = True

    groups = {}
    roots = {}
    recent = deque()
    gallery = defaultdict(list)
    for a in tracks.values():
        # Lists are in first-seen order. Remove expired candidates by end time.
        recent = deque(b for b in recent if a.first - b.last <= 3 * fps)
        candidates = {}
        if a.size >= 3 and a.pid not in conflicts:
            if a.value:
                for root in gallery[a.value]:
                    b = groups[root][-1]
                    anchor = tracks[root]
                    if b.last >= a.first or anchor.pid in conflicts:
                        continue
                    # Avoid appearance drift by testing the original evidence as well.
                    diff = max(appearance(a, b), appearance(a, anchor))
                    if diff < 13:
                        candidates[root] = (diff, "number + kit")
            for b in recent:
                if b.last >= a.first or b.size < 3:
                    continue
                root = roots[b.pid]
                if groups[root][-1] is not b or root in conflicts or b.pid in conflicts:
                    continue
                if a.value or b.value or tracks[root].value:
                    continue
                if frames[b.last]["segment"] != frames[a.first]["segment"]:
                    continue
                dt = (a.first - b.last) / fps
                p, q = samples[b.pid][-1][1], samples[a.pid][0][1]
                dist = math.hypot(p["u"] - q["u"], p["v"] - q["v"])
                diff = max(appearance(a, b), appearance(a, tracks[root]))
                if dist < 0.025 + 0.042 * dt and diff < 8:
                    candidates[root] = (diff + dist * 90, "appearance + position")
        ranked = sorted((v, root, reason) for root, (v, reason) in candidates.items())
        if ranked and (len(ranked) == 1 or ranked[1][0] - ranked[0][0] > 3):
            _, root, reason = ranked[0]
            groups[root].append(a)
            roster[root].setdefault("automatic", []).append(
                dict(
                    id=a.pid,
                    first=a.first,
                    last=a.last,
                    reason=reason,
                    original=roster.pop(a.pid),
                )
            )
            for i, p in samples[a.pid]:
                p["fragment"] = a.pid
                pts = frames[i]["points"]
                pts[root] = pts.pop(a.pid)
        else:
            root = a.pid
            groups[root] = [a]
            # An unresolved duplicate should not become a competing reference
            # for every later sighting. Keep distinct kit colours independent.
            if (
                a.value
                and a.size >= 3
                and root not in conflicts
                and all(
                    math.dist(a.look[4:6], tracks[r].look[4:6]) > 20
                    for r in gallery[a.value]
                )
            ):
                gallery[a.value].append(root)
        roots[a.pid] = root
        recent.append(a)
    return dict(
        tracklets=len(tracks),
        links=len(tracks) - len(groups),
        numbers=sum(bool(t.shirt) for t in tracks.values()),
        ambiguous=len(conflicts),
    )
