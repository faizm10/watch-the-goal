import copy
import json
import subprocess
import time
import wave

import numpy as np
import pytest

from conftest import frame_at
from test_coach import call, server  # noqa: F401
from test_export import streams
from test_merge import m
from watch_the_goal.export import music_cue
from watch_the_goal.media import probe
from watch_the_goal.project import Project


def test_story_reserves_featured_finish_and_undo_restores_suggestions(tmp_path, media):
    p = Project(tmp_path)
    sid = p.add_source(probe(media["long"]), "match")["id"]
    _, feature, _ = p.apply_detection(sid, [
        m(5, 22, ["run"], 18), m(43, 69, ["goal"], 64), m(83, 101, ["save"], 96)
    ])
    p.update_clip(feature["id"], start=46, crop=0.2, crop_end=0.7)
    p.feature_clip(feature["id"])
    p.apply_detection(sid, [m(5, 22, ["run"], 18), m(45, 68, ["new goal"], 64),
                            m(83, 101, ["save"], 96)])
    original = json.loads(p.file.read_text())
    assert p.instagram_story(32)["seconds"] <= 32
    clips = p.reel()
    assert len(clips) == 3
    assert clips[0]["end"] - clips[0]["start"] == pytest.approx(1.8)
    assert clips[-1]["id"] == feature["id"]
    assert (clips[-1]["start"], clips[-1]["end"], clips[-1]["crop_end"]) == (46, 69, 0.7)
    assert p.undo()["kind"] == "story"
    assert p.snapshot() == original


def test_one_play_retains_buildup_and_reaction(tmp_path, media):
    p = Project(tmp_path)
    sid = p.add_source(probe(media["long"]), "match")["id"]
    p.apply_detection(sid, [m(24, 53, ["goal"], 48)])
    p.instagram_story(32)
    clip, = p.reel()
    assert clip["end"] == 51.5
    assert clip["start"] == 30.5


@pytest.mark.parametrize("with_music", [False, True])
def test_instagram_api_exports_portrait_fit_and_pan_with_optional_mix(server, media, tmp_path, with_music):  # noqa: F811
    url, app = server
    p = app.project
    match = p.add_source(probe(media["long"]), "match")["id"]
    p.add_source(probe(media["portrait"]), "phone portrait")
    p.add_source(probe(media["silent"]), "phone silent")
    p.apply_detection(match, [m(2, 13, ["finish"], 10)])
    track = tmp_path / "music.wav"
    if with_music:
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "sine=frequency=880:duration=1", str(track)], check=True)
    json.load(call(f"{url}/api/recap", "POST", {
        "template": "instagram", "title": "Match day", "music": str(track) if with_music else "",
        "sources": {match: {"home": "Home", "away": "Away", "score": "1–0"}},
    }))
    json.load(call(f"{url}/api/reel/instagram", "POST", {"target": 16}))
    assert {p.source(c["source_id"])["name"] for c in p.reel()} == {"match", "phone portrait", "phone silent"}
    featured = next(c for c in p.reel() if c["source_id"] == match)
    json.load(call(f"{url}/api/clips/{featured['id']}", "PATCH", {"crop": 0, "crop_end": 1}))
    job_id = json.load(call(f"{url}/api/export", "POST", {"layout": "landscape"}))["job"]["id"]
    job = app.jobs.get(job_id)
    for _ in range(450):
        if job.status != "running":
            break
        time.sleep(.1)
    assert job.status == "done", job.error
    assert job.result["signature"] == p.reel_signature()
    assert job.result["duration"] == pytest.approx(sum(c["end"] - c["start"] for c in p.reel()), abs=.15)
    out = job.result["path"]
    v, a = streams(out)
    assert (v["width"], v["height"], v["codec_name"], a["codec_name"]) == (1080, 1920, "h264", "aac")
    assert abs(float(v["duration"]) - float(a["duration"])) < .1
    assert frame_at(out, .7).shape == (1920, 1080)
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-i", out, "-vn", "-af", "volumedetect",
                           "-f", "null", "-"], capture_output=True, text=True, check=True)
    peak = float(proc.stderr.split("max_volume: ")[1].split()[0])
    assert -40 < peak < -0.5

    offset = 0.0
    for clip in p.reel():
        if p.source(clip["source_id"])["name"] == "phone silent":
            break
        offset += clip["end"] - clip["start"]
    decoded = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(offset + .5), "-i", out,
                              "-t", "0.5", "-vn", "-ac", "1", "-f", "f32le", "-"],
                             capture_output=True, check=True).stdout
    assert (np.max(np.abs(np.frombuffer(decoded, dtype="<f4"))) > 0.01) == with_music


def test_music_cue_only_slips_when_multiple_cuts_hit_onsets(tmp_path):
    rate = 4000
    track = tmp_path / "pulse.wav"
    audio = np.zeros(5 * rate, dtype="<i2")
    pulse = (16000 * np.sin(np.arange(320) * (2 * np.pi * 90 / rate))).astype("<i2")
    for t in (1.30, 3.30):
        start = round(t * rate)
        audio[start:start + len(pulse)] = pulse
    with wave.open(str(track), "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(audio.tobytes())
    assert music_cue(str(track), [1.0, 3.0]) == pytest.approx(.30, abs=.06)
    assert music_cue(str(track), [1.0, 2.0]) == 0


def test_follow_accepts_a_coherent_pan_and_rejects_an_occlusion(monkeypatch):
    from watch_the_goal.vision import framing

    patch = np.random.default_rng(12).integers(0, 256, (40, 40, 3), dtype=np.uint8)

    def frames(path, times, max_side):
        for i, t in enumerate(times):
            image = np.full((360, 640, 3), 25, dtype=np.uint8)
            u = i / (len(times) - 1)
            x = round(220 + 130 * u * u * (3 - 2 * u))
            if path != "occluded" or u < .5:
                image[160:200, x - 20:x + 20] = patch
            yield t, image

    monkeypatch.setattr(framing, "sample_frames", frames)
    start, end = framing.pan_from_point("tracked", 0, 2, 220 / 640, .5)
    travel = 640 - 360 * 9 / 16
    assert start == pytest.approx((220 - 360 * 9 / 32) / travel, abs=.01)
    assert end == pytest.approx((350 - 360 * 9 / 32) / travel, abs=.01)
    assert framing.pan_from_point("occluded", 0, 2, 220 / 640, .5) is None


def test_rebuild_uses_the_uncut_windows_after_reload_and_is_undoable(tmp_path, media):
    p = Project(tmp_path)
    sid = p.add_source(probe(media["long"]), "match")["id"]
    plays = p.apply_detection(sid, [m(t, t + 14, ["run"], t + 10) for t in range(0, 100, 20)])
    plays[-1]["review"] = {"status": "done", "label": "likely_goal"}
    p.settings.update(template="instagram", end_card="Full time")
    p.set_style("cinematic")
    original = json.loads(p.file.read_text())
    assert p.instagram_story(12)["seconds"] <= 12
    assert p.reel()[-1]["id"] == plays[-1]["id"]
    reopened = Project(tmp_path)
    small_cut = copy.deepcopy(reopened.snapshot())
    assert reopened.instagram_story(32)["seconds"] <= 32
    assert len(reopened.reel()) == 4
    assert reopened.reel()[-1]["start"] == plays[-1]["story_original"]["start"]
    assert not reopened.instagram_story(32)["changed"]
    assert reopened.undo()["kind"] == "story"
    assert reopened.snapshot() == small_cut
    p.undo()
    assert p.snapshot() == original


def test_story_keeps_user_choices_even_over_budget_and_undo_respects_new_choices(tmp_path, media):
    p = Project(tmp_path)
    sid = p.add_source(probe(media["long"]), "match")["id"]
    first, skip, removed, finish = p.apply_detection(
        sid, [m(t, t + 12, ["run"], t + 8) for t in (0, 20, 40, 60)])
    p.update_clip(first["id"], status="kept", start=2)
    p.update_clip(skip["id"], status="skipped")
    p.update_clip(removed["id"], status="candidate")
    p.add_source(probe(media["portrait"]), "phone")
    phone = p.reel()[-1]
    p.update_clip(phone["id"], status="kept")
    p.feature_clip(finish["id"])
    assert p.instagram_story(12)["seconds"] > 12
    assert p.reel() == [first, phone, finish]
    assert first["start"] == 2 and phone["end"] == 4
    p.update_clip(finish["id"], status="skipped")
    assert p.settings["featured_clip"] is None
    p.undo()
    assert finish["status"] == skip["status"] == "skipped"
    assert removed["status"] == "candidate"


def test_story_counts_directed_duration_and_leaves_edited_effects_intact(tmp_path, media):
    p = Project(tmp_path)
    sid = p.add_source(probe(media["long"]), "match")["id"]
    first, _ = p.apply_detection(sid, [m(0, 10, ["run"], 7), m(30, 40, ["run"], 37)])
    p.set_style("hype")
    p.update_clip(first["id"], status="kept", effects=[{"id": "fx_freeze", "on": True, "hold": 4}])
    before = json.loads(p.file.read_text())
    assert p.instagram_story(12)["seconds"] == 14
    assert p.snapshot() == before


def test_template_switch_signature_music_and_reset(server, media, tmp_path):  # noqa: F811
    from watch_the_goal import chat

    url, app = server
    p = app.project
    p.add_source(probe(media["sixty"]), "phone")
    clip = p.reel()[0]
    p.settings.update(layout="square", title="Final", end_card="FT")
    p.update_clip(clip["id"], crop=.2)
    plain = p.reel_signature()
    json.load(call(f"{url}/api/recap", "POST", {"template": "instagram", "title": "Final"}))
    vertical = p.reel_signature()
    assert vertical != plain and vertical == p.reel_signature("landscape")
    p.update_clip(clip["id"], crop_end=.8)
    pan = p.reel_signature()
    assert pan != vertical
    track = tmp_path / "music.wav"
    with wave.open(str(track), "wb") as f:
        f.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        f.writeframes(bytes(16000))
    json.load(call(f"{url}/api/recap", "POST", {"template": "instagram", "title": "Final", "music": str(track)}))
    assert "Shape: portrait" in chat.listing(p) and str(track) not in chat.listing(p)
    applied, notes = chat.apply_edits(p, [{"op": "layout", "layout": "landscape"}])
    assert not applied and notes and p.settings["layout"] == "square"
    mix = p.reel_signature()
    assert mix != pan and mix == Project(p.workspace).reel_signature()
    track.unlink()
    assert p.reel_signature() != mix
    chat.apply_edits(p, [{"op": "title", "text": "New title"}])
    assert p.settings["template"] == "instagram" and p.settings["title"] == "New title"
    json.load(call(f"{url}/api/recap", "POST", {"template": "plain", "title": "Final"}))
    assert p.reel_signature() == plain
    assert p.settings["layout"] == "square" and p.settings["end_card"] == "FT"
    p.feature_clip(clip["id"])
    p.remove_source(clip["source_id"])
    assert p.settings["featured_clip"] is None
    p.reset()
    assert p.settings["music"] == "" and p.settings["template"] == "plain"


def test_story_invalid_requests_are_atomic_and_tracking_respects_concurrent_edits(server, media, monkeypatch):  # noqa: F811
    from urllib.error import HTTPError

    url, app = server
    p = app.project
    p.add_source(probe(media["sixty"]), "phone")
    clip = p.reel()[0]
    endpoint = f"{url}/api/clips/{clip['id']}"
    original = json.loads(p.file.read_text())
    for path, method, body in [
        (endpoint, "PATCH", {"crop": .25, "crop_end": True}),
        (endpoint, "PATCH", {"crop_end": .8}),
        (endpoint + "/follow", "POST", {"x": None, "y": .4}),
        (url + "/api/reel/instagram", "POST", {"target": 91}),
        (url + "/api/reel/feature", "POST", {"clip_id": "absent"}),
        (url + "/api/recap", "POST", {"template": "instagram", "music": str(media["long"])}),
    ]:
        with pytest.raises(HTTPError) as exc:
            call(path, method, body)
        assert exc.value.code == 400
        assert p.snapshot() == original

    def track(*args):
        p.update_clip(clip["id"], crop=.3)
        return .1, .9

    monkeypatch.setattr("watch_the_goal.server.pan_from_point", track)
    with pytest.raises(HTTPError, match="Bad Request"):
        call(endpoint + "/follow", "POST", {"x": .4, "y": .5})
    assert clip["crop"] == .3 and clip.get("crop_end") is None
