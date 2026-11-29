"""Edit plans from a clip's anchor, goal box, tag and frame rate. No video."""

import copy

import pytest

from watch_the_goal import director
from watch_the_goal.media import probe
from watch_the_goal.project import Project


def clip(**over):
    base = {
        "id": "clip_goal",
        "start": 10.0,
        "end": 22.0,
        "anchor": 18.0,
        "reasons": ["motion near the marked left goal for 1.2s"],
        "edited": False,
        "origin": "detected",
        "status": "candidate",
    }
    base.update(over)
    return base


def source(**over):
    base = {
        "id": "src_1",
        "info": {"fps": 60, "duration": 3600, "width": 1920, "height": 1080},
        "goal_areas": [{"x": 0.02, "y": 0.42, "w": 0.12, "h": 0.22}],
        "calls": [{"id": "call_1", "clip_id": "clip_goal", "label": "goal", "t": 18.0}],
        "play": {"start": 0.0, "end": 3600.0, "break": None},
    }
    base.update(over)
    return base


def by_type(plan):
    return {e["type"]: e for e in plan["effects"]}


def test_anchor_builds_slow_freeze_zoom_and_tagged_text():
    plan = director.build_plan(clip(), source(), "hype")
    fx = by_type(plan)
    assert set(fx) == {"speed", "freeze", "zoom", "text"}
    assert fx["speed"]["rate"] == 0.5
    assert fx["speed"]["to"] - fx["speed"]["from"] == pytest.approx(2.0)
    assert "slow-mo on the finish" in fx["speed"]["reason"]
    assert fx["freeze"]["hold"] == 0.5
    assert "freeze frame" in fx["freeze"]["reason"]
    assert fx["zoom"]["scale"] == pytest.approx(1.55)
    assert fx["zoom"]["target"]["x"] < 0.2  # the left goal, not the centre
    assert fx["text"]["text"] == "GOAL · 1'"
    assert len(fx["text"]["text"]) <= 60
    assert all(e["on"] is False for e in plan["effects"])
    # 12 s source, 2 s at 0.5× adds 2 s, freeze adds 0.5 s, once the effects are on.
    for effect in plan["effects"]:
        effect["on"] = True
    assert director.output_duration({**clip(), "plan": plan}) == pytest.approx(14.5)
    assert director.timeline(12, plan["effects"])[-1].out_to == pytest.approx(14.5)


def test_thirty_fps_caps_the_slow_section():
    plan = director.build_plan(clip(), source(info={"fps": 30, "duration": 3600}), "cinematic")
    speed = by_type(plan)["speed"]
    assert speed["to"] - speed["from"] == pytest.approx(1.0)
    assert by_type(plan)["freeze"]["hold"] == 0.8


def test_no_anchor_skips_picture_effects_and_keeps_a_tag():
    plan = director.build_plan(clip(anchor=None), source(), "hype")
    assert [e["type"] for e in plan["effects"]] == ["text"]
    assert director.output_duration({**clip(anchor=None), "plan": plan}) == pytest.approx(12)


def test_no_goal_box_zooms_the_centre():
    plan = director.build_plan(clip(reasons=["crowd noise"]), source(goal_areas=[]), "hype")
    zoom = by_type(plan)["zoom"]
    assert zoom["target"] == {"x": 0.5, "y": 0.5}
    assert "centre of the frame" in zoom["reason"]


def test_untagged_clip_has_no_text():
    plan = director.build_plan(clip(), source(calls=[]), "hype")
    assert "text" not in by_type(plan)
    plan = director.build_plan(clip(), source(calls=[{"clip_id": "clip_goal", "label": "other", "t": 18}]), "hype")
    assert "text" not in by_type(plan)


def test_edited_effect_is_kept_when_the_plan_is_rebuilt():
    first = director.build_plan(clip(), source(), "hype")
    zoom = by_type(first)["zoom"]
    zoom["on"] = False
    zoom["edited"] = True
    second = director.build_plan(clip(), source(), "cinematic", first)
    kept = by_type(second)["zoom"]
    assert kept["on"] is False and kept["edited"] is True
    assert kept["id"] in second["edited_effects"]
    # The freeze was not edited, so the cinematic preset replaces it.
    assert by_type(second)["freeze"]["hold"] == 0.8
    assert by_type(second)["freeze"]["edited"] is False


def test_crop_window_stays_inside_the_frame():
    for scale in (1.0, 1.35, 1.6, 4.0):
        for target in ({"x": 0, "y": 0}, {"x": 1, "y": 1}, {"x": 0.5, "y": 0.5}, {"x": -2, "y": 3}):
            x, y, w, h = director.crop_window(1920, 1080, target, scale)
            assert x >= -1e-6 and y >= -1e-6
            assert x + w <= 1920 + 1e-6
            assert y + h <= 1080 + 1e-6
            assert w > 0 and h > 0


def test_style_none_is_not_a_plan_and_does_not_stretch_the_meter():
    assert director.build_plan(clip(), source(), "none") is None
    plan = director.build_plan(clip(), source(), "hype")
    for effect in plan["effects"]:
        effect["on"] = True
    stretched = {**clip(), "plan": plan}
    assert director.played_length(stretched, "none") == pytest.approx(12)
    assert director.played_length(stretched, "hype") == pytest.approx(14.5)


def test_old_project_loads_and_effect_edits_do_not_mark_the_clip(tmp_path, media):
    ws = tmp_path / "old"
    ws.mkdir()
    info = probe(media["timecode"]).to_dict()
    (ws / "project.json").write_text(
        '{"sources": [], "clips": [], "order": [], "exports": [], "settings": {"template": "plain"}}'
    )
    project = Project(ws)
    assert project.settings["style"] == "none"
    src = project.add_source(probe(media["timecode"]), "timecode.mp4")
    src["kind"] = "long"
    added = project._make_clip(src, 1, 8, "candidate", "detected", ["crowd noise"], 4)
    project._insert_clip(added)
    project.save()
    project.set_style("hype")
    assert added["edited"] is False
    assert added["plan"]["style"] == "hype"
    project.update_clip(added["id"], effects=[{"id": "fx_zoom", "on": False}])
    assert added["edited"] is False
    zoom = next(e for e in added["plan"]["effects"] if e["type"] == "zoom")
    assert zoom["on"] is False and zoom["edited"] is True
    project.undo()
    assert next(e for e in added["plan"]["effects"] if e["type"] == "zoom")["on"] is False
    # A user edit keeps the suggestion when analysis runs again.
    project.update_clip(added["id"], effects=[{"id": "fx_freeze", "on": False}])
    before = copy.deepcopy(added)
    project.apply_detection(src["id"], [])
    assert added["id"] in project.clips
    assert project.clips[added["id"]]["plan"]["edited_effects"] == before["plan"]["edited_effects"]
    assert info["path"]  # the fixture file is only read


def test_trimming_moves_the_hold_and_keeps_it_inside_the_clip(tmp_path, media):
    project = Project(tmp_path / "ws")
    src = project.add_source(probe(media["timecode"]), "timecode.mp4")
    src["kind"] = "long"
    src["info"]["duration"] = 3600
    added = project._make_clip(src, 10, 22, "kept", "detected", ["motion near the marked left goal"], 18)
    project._insert_clip(added)
    project.set_style("hype")
    assert next(e for e in added["plan"]["effects"] if e["type"] == "freeze")["at"] == pytest.approx(8)
    project.update_clip(added["id"], start=14, end=22)
    freeze = next(e for e in added["plan"]["effects"] if e["type"] == "freeze")
    assert freeze["at"] == pytest.approx(4)  # still the frame at 18s, now 4s into the clip
    assert 0 <= freeze["at"] <= added["end"] - added["start"]
    reloaded = Project(tmp_path / "ws").clip(added["id"])
    assert next(e for e in reloaded["plan"]["effects"] if e["type"] == "freeze")["at"] == pytest.approx(4)
    project.undo()
    freeze = next(e for e in added["plan"]["effects"] if e["type"] == "freeze")
    assert added["start"] == 10 and freeze["at"] == pytest.approx(8)


def test_tagging_writes_the_title_and_keeps_an_edited_effect(tmp_path, media):
    project = Project(tmp_path / "ws")
    src = project.add_source(probe(media["timecode"]), "timecode.mp4")
    src["kind"] = "long"
    added = project._make_clip(src, 1, 8, "kept", "detected", ["crowd noise"], 4)
    project._insert_clip(added)
    project.set_style("hype")
    assert not any(e["type"] == "text" for e in added["plan"]["effects"])
    project.update_clip(added["id"], effects=[{"id": "fx_zoom", "on": False}])
    call = project.add_call(src["id"], 4, "goal", added["id"])
    effects = {e["type"]: e for e in added["plan"]["effects"]}
    assert effects["text"]["text"] == "GOAL"
    assert effects["text"]["edited"] is False
    assert effects["zoom"]["on"] is False and effects["zoom"]["edited"] is True
    project.remove_call(src["id"], call["id"])
    assert not any(e["type"] == "text" for e in added["plan"]["effects"])
    assert next(e for e in added["plan"]["effects"] if e["type"] == "zoom")["on"] is False
