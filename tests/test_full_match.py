"""Offline regression cases for long jobs and match-local identity decisions."""

import copy

import numpy as np
import pytest

from watch_the_goal.replay import analytics, extract, identity, jersey, tracking
from watch_the_goal.replay.jobs import ReplayJobs, window


def detection(n, color=120, u=0.5):
    p = dict(
        u=u,
        v=0.5,
        box=[u - 0.03, 0.35, u + 0.03, 0.5],
        kit=[70, color, color],
        look=[70, color, color] * 9,
        confidence=0.9,
        state="observed",
    )
    if n:
        p["reading"] = [n, 0.99]
    return p


def fixture(spans, cut=False):
    frames = [
        dict(t=i / 2, segment=1 if not cut or i < 4 else 2, mapped=False, points={})
        for i in range(50)
    ]
    roster = {"ball": dict(role="ball", team=None)}
    for pid, start, n, color in spans:
        roster[pid] = dict(role="player", team="home")
        for row in frames[start : start + 4]:
            row["points"][pid] = detection(n, color)
    report = identity.reconnect(frames, roster, 2)
    return dict(
        frames=frames,
        roster=roster,
        fps=2,
        source={"model": "mock", "identity": report},
        directions={},
    )


def test_reappearance_after_cut_preserves_evidence_and_separates():
    raw = fixture([("A", 0, "14", 120), ("B", 42, "14", 123)], True)
    assert raw["source"]["identity"]["links"] == 1
    assert raw["frames"][42]["points"]["A"]["fragment"] == "B"
    assert "A" not in raw["frames"][41]["points"]
    edit = dict(action="separate", track="A", frame=42, other="B")
    reviewed = analytics.analyse(
        copy.deepcopy(raw),
        [
            dict(action="bookmark", track="A", frame=42),
            dict(action="event", actor="A", kind="touch", status="confirmed", frame=42),
            edit,
        ],
    )
    assert reviewed["bookmarks"]["B"] == [42]
    assert reviewed["events"][0]["actor"] == "B"
    assert "B" in reviewed["frames"][42]["points"]
    assert not reviewed["roster"]["A"]["automatic"]
    with pytest.raises(ValueError):
        analytics.analyse(raw, [edit, edit])


def test_same_shirt_number_is_not_enough():
    raw = fixture(
        [
            ("A", 0, "22", 120),
            ("B", 2, "22", 122),
            ("C", 12, "22", 170),
            ("D", 20, "29", 120),
        ]
    )
    assert raw["source"]["identity"]["links"] == 0
    assert raw["roster"]["A"]["ocr"]["ambiguous"]
    assert raw["roster"]["B"]["ocr"]["ambiguous"]
    assert not fixture([("A", 0, "22", 120), ("C", 12, "22", 170)])["source"][
        "identity"
    ]["links"]


def test_short_appearance_match_and_abstentions():
    spans = [("A", 0, None, 120), ("B", 6, None, 123)]
    assert fixture(spans)["source"]["identity"]["links"] == 1
    assert not fixture(spans, True)["source"]["identity"]["links"]
    assert not fixture(spans + [("C", 0, None, 122)])["source"]["identity"]["links"]
    assert not fixture([("A", 0, None, 120), ("B", 42, None, 120)])["source"][
        "identity"
    ]["links"]
    tracker = extract.Tracker()
    tracker.step([detection("22", 115)], 0, True)
    assert list(tracker.step([detection("22", 170)], 0.5, False)) == ["P2"]


def test_ocr_decoder_and_consensus():
    def scores(codes):
        return np.eye(37, dtype=np.float32)[codes] * 12

    assert jersey.decode(scores([0, 3, 3, 0, 3, 0]))[0] == "22"
    for codes in ([0, 0], [3, 11, 0], [1, 2, 3, 0]):
        assert jersey.decode(scores(codes)) is None
    assert jersey.decode(np.ones((3, 37))) is None
    assert jersey.locate(np.zeros((36, 36, 3), np.uint8)) is None
    assert identity.number([(0, detection("14"))]) is None
    assert (
        identity.number([(i, detection(n)) for i, n in enumerate(["14", "14", "16"])])
        is None
    )
    assert identity.number([(i, detection("14")) for i in range(3)])["value"] == "14"


def test_long_video_remux_and_resume(tmp_path):
    import subprocess

    class Detector:
        calls = 0

        def detect_objects(self, image):
            self.calls += 1
            return np.zeros((0, 5)), np.zeros((0, 5))

        def detect_balls(self, image):
            return np.zeros((0, 5))

    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=64x64:r=5:d=152",
            "-c:v",
            "libx264",
            str(tmp_path / "source.mp4"),
        ],
        check=True,
    )
    spec = ReplayJobs.video_spec("match.mp4", "yolox", "test", 0, 0, 151.95, False)
    assert spec["seconds"] == 152 and spec["full"]
    detector = Detector()
    video = extract.prepare(tmp_path, spec, lambda *_: None)

    def stop(*_):
        if detector.calls == 260:
            raise RuntimeError

    with pytest.raises(RuntimeError):
        extract.observations(video, tmp_path, detector, stop, 2)
    result = extract.observations(video, tmp_path, detector, lambda *_: None, 2)
    assert len(result) == detector.calls == 304
    assert result[-1]["t"] == 151.5
    assert not result[260]["cut"]
    assert result == extract.observations(video, tmp_path, detector, lambda *_: None, 2)
    assert detector.calls == 304
    window(0, 5400)
    assert (
        ReplayJobs.video_spec("match.mp4", "yolox", "test", 7, 0, 5401.1, True)[
            "seconds"
        ]
        == 5395
    )


def test_metrica_full_import_and_explicit_window(tmp_path):
    files = []
    for side in ("home", "away"):
        file = tmp_path / side
        file.write_text(
            "csv\n,,,1,,,\nPeriod,Frame,Time,X,Y,Ball,Y\n"
            + "".join(f"1,{i + 1},{i / 25},.25,.5,.3,.5\n" for i in range(3050))
        )
        files.append(file)
    assert len(tracking.metrica(files, 0, 121)["frames"]) == 3025
    d = tracking.metrica(files, 0, 0)
    assert d["fps"] == 5 and len(d["frames"]) == 610
    assert d["frames"][-1]["t"] == 121.8


def test_partial_digit_does_not_push_track_to_a_bystander():
    tracker = extract.Tracker()
    tracker.step([detection("29", 120, 0.17)], 0, True)
    tracker.step([{**detection("29", 120, 0.17), "v": 0.482}], 0.5, False)
    tracks = tracker.step(
        [detection(None, 125, 0.10), detection("9", 120, 0.17)], 1, False
    )
    assert tracks["P1"]["u"] == 0.17
    assert tracker.last_read["P1"] == "29"
    assert "P1" not in tracker.step([detection("19", 120, 0.17)], 1.5, False)
    assert "P1" not in tracker.step([detection(None, 120, 0.10)], 1.6, False)
