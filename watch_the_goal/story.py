"""Choose a short opening, supporting plays and a finish without editing the project."""

from . import director
from .recap import END_SECONDS, REEL_TITLE_SECONDS

MAX_PLAYS = 4
HOOK = REEL_TITLE_SECONDS


def _anchor(clip):
    anchor = (clip.get("suggested_trim") or {}).get("anchor")
    if anchor is None:
        anchor = clip.get("anchor")
    if anchor is not None and clip["start"] <= anchor <= clip["end"]:
        return anchor
    return None


def _window(clip, seconds, hook=False):
    start, end = clip["start"], clip["end"]
    anchor = _anchor(clip)
    if anchor is None:
        end = min(end, start + seconds)
    else:
        # Tease the finish in the opener. Elsewhere keep the reaction, too.
        tail = 0 if hook else min(3.5, seconds / 3)
        end = min(end, max(start + seconds, anchor + tail))
    return round(max(start, end - seconds), 3), round(end, 3)


def build(clips, sources, settings, target):
    """Return clip updates and the desired order of kept IDs.

    Rebuild from the uncut windows, even after a reload. User selections,
    trims, captions and effect edits take precedence over an earlier build.
    """
    featured = settings.get("featured_clip")
    calls = {call["clip_id"]: call["label"] for s in sources for call in s.get("calls", [])
             if call.get("clip_id")}
    index = {s["id"]: i for i, s in enumerate(sources)}
    fixed, pool, updates = [], [], {}
    for clip in clips:
        cid = clip["id"]
        if clip["status"] == "skipped":
            continue
        protected = (clip.get("selection_edited") or clip.get("edited") or clip.get("caption")
                     or director.has_user_edits(clip))
        if protected or (clip["status"] == "kept" and clip["origin"] != "short-clip"
                         and not clip.get("story_original")):
            if clip["status"] == "kept" or cid == featured:
                fixed.append(clip)
                if clip["status"] != "kept":
                    updates[cid] = {"status": "kept"}
            continue
        review = clip.get("review") or {}
        label = calls.get(cid) or review.get("label")
        if label == "other" and cid != featured and clip["status"] == "candidate":
            continue
        base = {**clip, **(clip.get("story_original") or {})}
        pool.append(base)
        updates[cid] = dict(start=base["start"], end=base["end"], status="candidate", story_original=None)

    def priority(c):
        label = calls.get(c["id"]) or (c.get("review") or {}).get("label")
        goal = label in ("goal", "likely_goal") or (not calls.get(c["id"]) and "goal" in (c.get("tags") or []))
        return (c["id"] != featured, not goal, c.get("rank") or 9999, index[c["source_id"]], c["start"])

    pool.sort(key=priority)
    finish = min(fixed + pool, key=priority, default=None)
    if not finish:
        return {}, []
    remaining = target - (END_SECONDS if settings.get("end_card") else 0)
    remaining -= sum(director.played_length(c, settings["style"]) for c in fixed)
    middle = [c["id"] for c in fixed if c is not finish]
    opening = []

    def take(clip, seconds, hook=False):
        nonlocal remaining
        start, end = _window(clip, seconds, hook)
        updates[clip["id"]] = dict(start=start, end=end, status="kept",
                                   story_original=dict(start=clip["start"], end=clip["end"]))
        remaining -= end - start
        return clip["id"]

    if finish in pool:
        pool.remove(finish)
        if (remaining < 1 or len(fixed) >= MAX_PLAYS) and finish["id"] != featured:
            return updates, middle
        reserve = 4 if pool and len(fixed) < MAX_PLAYS - 1 else 0
        budget = max(6, remaining - reserve)
        if finish["id"] != featured:
            budget = min(budget, remaining)
        take(finish, min(21, budget))
    if pool and remaining >= HOOK and len(middle) + 1 < MAX_PLAYS:
        opening.append(take(pool.pop(0), HOOK, hook=True))
    for clip in pool:
        if len(opening) + len(middle) + 1 >= MAX_PLAYS or remaining < 2:
            break
        middle.append(take(clip, min(10, remaining)))
    return updates, opening + middle + [finish["id"]]
