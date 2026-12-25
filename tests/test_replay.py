"""Offline replay regressions. All points, shirts and clocks here are synthetic."""

import io
import json
import threading
import urllib.error
import urllib.request

import cv2
import numpy as np
import pytest

from watch_the_goal.app import App
from watch_the_goal.replay import analyst, analytics, extract, tracking
from watch_the_goal.replay.jobs import ReplayJobs
from watch_the_goal.server import make_server


def point(x, y=34):
    return dict(x=x, y=y, state="observed", confidence=0.8)


def example():
    frames = []
    for i in range(6):
        pts = dict(
            H1=point(10 + i),
            H2=point(17),
            A3=point(21),
            ball=point([10, 11, 14, 17, 21, 21][i]),
        )
        frames.append(dict(t=i / 5, segment=1, points=pts, mapped=True))
    return dict(
        version=1,
        source={},
        directions={"1": 1},
        fps=5,
        frames=frames,
        roster={
            p: dict(
                team="home"
                if p.startswith("H")
                else "away"
                if p.startswith("A")
                else None,
                role="ball" if p == "ball" else "player",
            )
            for p in pts
        },
    )


def test_sparse_samples_and_estimators():
    d = analytics.analyse(example(), [])
    assert d["stats"]["H1"]["distance"] == 5
    assert d["possession"] == {"home": 4, "away": 2}
    assert [(e["actor"], e["other"]) for e in d["events"] if e["kind"] == "pass"] == [
        ("H1", "H2")
    ]
    assert {"turnover", "interception", "defensive transition"} <= {
        e["kind"] for e in d["events"]
    }
    assert analyst.ask(d, "Show turnovers")["links"][0]["frame"] == 4
    raw = example()
    del raw["frames"][2]["points"]["ball"]
    del raw["frames"][2]["points"]["H1"]
    d = analytics.analyse(raw, [])
    assert d["frames"][2]["points"]["ball"]["state"] == "interpolated"
    assert d["frames"][2]["owner"] is None
    assert d["stats"]["H1"]["distance"] == 3
    assert not any(e["kind"] == "pass" for e in d["events"])
    d = analytics.analyse(example(), [dict(action="remove", track="ball", frame=2)])
    assert "ball" not in d["frames"][2]["points"]


def test_cuts_jumps_and_edits():
    raw = example()
    raw["frames"][3]["segment"] = 2
    raw["frames"][4]["points"]["H1"] = point(95)
    d = analytics.analyse(raw, [])
    assert d["stats"]["H1"]["distance"] == 2
    assert not d["events"]
    raw = example()
    raw["frames"][2]["points"]["ball"] = point(94)
    assert not any(e["kind"] == "pass" for e in analytics.analyse(raw, [])["events"])
    d = analytics.analyse(
        example(), [dict(action="event", frame=3, kind="pass", status="rejected")]
    )
    assert not analyst.ask(d, "Show passes")["links"]
    d = analytics.analyse(
        example(),
        [
            dict(action="swap", frame=3, track="H1", other="H2"),
            dict(action="assign", frame=2, track="A3", role="referee", team=None),
        ],
    )
    assert d["frames"][2]["points"]["H1"]["x"] == 12
    assert d["frames"][3]["points"]["H1"]["x"] == 17
    assert "away" not in d["possession"]


def test_mapping_and_role_inference():
    raw = example()
    raw["source"]["model"] = "mock"
    raw["frames"] *= 2
    for f in raw["frames"]:
        f["mapped"] = False
        f["points"] = {
            "H1": dict(u=0.04, v=0.5, state="observed"),
            "H2": dict(u=0.52, v=0.46, state="observed"),
        }
    raw["roster"]["H2"]["kit_outlier"] = True
    pairs = [[0, 0, 0, 0], [1, 0, 1, 0], [1, 1, 1, 1], [0, 1, 0, 1]]
    d = analytics.analyse(
        raw, [dict(action="map", pairs=pairs, frame=0, direction="right")]
    )
    assert d["frames"][0]["points"]["H1"]["x"] == 4.2
    assert d["roster"]["H1"]["role"] == "keeper"
    assert d["roster"]["H2"]["role"] == "referee"
    for bad in [
        None,
        [],
        [[0, 0, 0, 0]] * 4,
        [["x"] * 4] * 4,
        pairs[:3] + [[1, 1, 0, 0]],
    ]:
        with pytest.raises(ValueError):
            analytics.homography(bad)


def test_tracklet_one_to_one_occlusion_and_cut():
    tracker = extract.Tracker()
    shirt = dict(u=0.2, v=0.4, kit=[125, 92, 104])
    assert list(tracker.step([shirt], 0, True)) == ["P1"]
    tracker.step([], 0.2, False)
    assert list(tracker.step([shirt, shirt], 0.4, False)) == ["P1", "P2"]
    assert list(tracker.step([shirt], 0.6, True)) == ["P3"]
    assert list(tracker.step([shirt], 1.4, False)) == ["P4"]
    image = np.zeros((270, 480, 3), np.uint8)
    cv2.rectangle(image, (50, 30), (420, 220), (50, 130, 40), -1)
    assert len(extract.propose(image)) == 4
    assert extract.propose(np.zeros_like(image)) is None


def test_planner_validation_and_citations():
    class Fake:
        def plan(self, q, schema):
            assert schema["additionalProperties"] is False
            return {"tool": "distance"} if "ran" in q else {"tool": "summary"}

    data = analytics.analyse(example(), [])
    answer = analyst.ask(data, "Who ran most?", Fake())
    assert "5.0 m" in answer["answer"] and answer["links"][0]["frame"] == 1
    assert analyst.ask(data, "Show turnovers", Fake())["plan"]["tool"] == "timeline"
    assert analyst.ask(data, "Why did we concede?")["plan"]["tool"] == "unsupported"

    class Invalid:
        def plan(self, *a):
            return {"tool": "distance", "answer": "999"}

    out = analyst.ask(data, "Who ran the farthest?", Invalid())
    assert out["provider"].startswith("Offline") and "999" not in out["answer"]


def test_csv_clock_and_missing(tmp_path):
    files = []
    for n in (3, 7):
        file = tmp_path / f"{n}.csv"
        file.write_text(
            f",,,Home,,,\n,,,{n},,,\nPeriod,Frame,Time [s],Player{n},,Ball,\n"
            + "".join(f"1,{i},{i / 25},0.5,0.25,NaN,NaN\n" for i in range(1, 26))
        )
        files.append(file)
    d = tracking.metrica(files, 0, 1)
    assert len(d["frames"]) == 25 and d["frames"][0]["points"]["H3"]["x"] == 52.5
    assert "ball" not in d["frames"][0]["points"]
    file.write_text(file.read_text().replace("0.04", "0.41"))
    with pytest.raises(ValueError, match="clocks"):
        tracking.metrica(files, 0, 1)


def test_checkpoint_resume_skips_saved_detections(media, tmp_path):
    class Detector:
        def __init__(self):
            self.calls = 0

        def detect_objects(self, frame):
            self.calls += 1
            return np.array([[10, 15, 30, 70, 0.8]]), np.zeros((0, 5))

        def detect_balls(self, image):
            return np.zeros((0, 5))

    video = extract.prepare(
        tmp_path_with_video(tmp_path, media), dict(start=0, seconds=2), lambda *_: None
    )
    detector = Detector()

    def interrupt(*args):
        if detector.calls == 5:
            raise RuntimeError

    with pytest.raises(RuntimeError):
        extract.observations(video, tmp_path, detector, interrupt)
    rows = extract.observations(video, tmp_path, detector, lambda *_: None)
    assert len(rows) == detector.calls == 10
    assert sum(r["cut"] for r in rows) == 1


def tmp_path_with_video(folder, media):
    (folder / "source.mp4").write_bytes(media["timecode"].read_bytes())
    return folder


def test_same_recording_is_analysed_again_when_the_video_is_gone(tmp_path):
    jobs = ReplayJobs(tmp_path)
    jobs.retry = lambda key: jobs.jobs[key]  # don't process
    spec = dict(model="yolox", sha256="x", start=0, seconds=5)
    old = jobs.enqueue(spec)
    old["status"] = "ready"
    (jobs.root / old["id"] / "preview.mp4").touch()
    assert jobs.enqueue(spec) is old
    (jobs.root / old["id"] / "preview.mp4").unlink()
    assert jobs.enqueue(spec)["id"] != old["id"]
    assert old["id"] in jobs.jobs


def test_upload_validation_and_interruption(tmp_path):
    jobs = ReplayJobs(tmp_path)
    for size in [0, -1, 4, 20, 3 << 30]:
        with pytest.raises(ValueError):
            jobs.upload(io.BytesIO(b"junk"), size, "../v.mp4", "yolox", 0, 30)
    assert not list(jobs.root.iterdir())
    with pytest.raises(ValueError):
        jobs.folder("../../etc")
    with pytest.raises(ValueError):
        jobs.sample(0, -1)
    folder = jobs.root / ("d" * 32)
    folder.mkdir()
    tracking.write(
        folder / "job.json", dict(id=folder.name, status="running", progress=0.3)
    )
    assert ReplayJobs(tmp_path).list()[0]["status"] == "interrupted"


def test_cancel_retry_cache_and_revision(tmp_path, monkeypatch):
    jobs = ReplayJobs(tmp_path)
    entered, go = threading.Event(), threading.Event()

    def download(root, progress):
        entered.set()
        go.wait(4)
        progress(0.5, "Halfway")
        return []

    monkeypatch.setattr(tracking, "sample_files", download)
    monkeypatch.setattr(tracking, "metrica", lambda *args: example())
    key = jobs.sample(0, 1)["id"]
    assert entered.wait(3)
    jobs.cancel(key)
    go.set()
    jobs.pool.submit(lambda: None).result(timeout=3)
    assert jobs.list()[0]["status"] == "cancelled"
    jobs.retry(key)
    jobs.pool.submit(lambda: None).result(timeout=3)
    assert jobs.sample(0, 1)["id"] == key
    assert (
        jobs.result(key, dict(action="place", track="H1", frame=1, x=12, y=34), 0)[
            "revision"
        ]
        == 1
    )
    with pytest.raises(ValueError, match="changed"):
        jobs.result(key, "undo", 0)
    jobs.close()
    again = ReplayJobs(tmp_path)
    assert again.result(key)["frames"][1]["points"]["H1"]["state"] == "reviewed"
    assert again.result(key, "undo", 1)["frames"][1]["points"]["H1"]["x"] == 11


def test_local_api_and_failed_job(tmp_path, monkeypatch):
    server = make_server(App(tmp_path), "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/api/replay/"

    def fail(*args):
        raise ValueError("unavailable")

    monkeypatch.setattr(tracking, "sample_files", fail)
    try:
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(
                urllib.request.Request(
                    url + "sample",
                    b"{}",
                    {
                        "Content-Type": "application/json",
                        "Origin": "https://example.com",
                    },
                )
            )
        req = urllib.request.Request(
            url + "sample", b"{}", {"Content-Type": "application/json"}
        )
        assert urllib.request.urlopen(req).status == 202
        server.RequestHandlerClass.replays.pool.submit(lambda: None).result(timeout=3)
        j = json.load(urllib.request.urlopen(url + "jobs"))[0]
        assert j["status"] == "failed" and j["message"] == "unavailable"
    finally:
        server.shutdown()
        server.server_close()


def test_motion_propagation_bounds_and_failure():
    from watch_the_goal.replay.camera import motion, mappings

    image = np.random.default_rng(2).integers(0, 255, (360, 640), dtype=np.uint8)
    shifted = np.roll(image, 6, axis=1)
    link = motion(image, shifted, [])
    assert link[0][2] == pytest.approx(-6 / 640, abs=0.002)
    assert motion(np.zeros_like(image), image, []) is None
    rows = [dict(t=i, segment=1, to_previous=link) for i in range(10)]
    rows[1]["to_previous"] = None
    mapped = list(mappings(rows, 2, np.eye(3), True))
    assert [f["t"] for f, _ in mapped] == [2, 1, 3, 4, 5, 6, 7]
    assert mapped[1][1][0, 2] == pytest.approx(6 / 640, abs=0.002)


def test_directional_tools_and_coverage():
    d = example()
    for side, team in [("H", "home"), ("A", "away")]:
        for k in range(4, 12):
            pid = side + str(k)
            d["roster"][pid] = dict(team=team, role="player")
            for f in d["frames"]:
                f["points"][pid] = point(
                    20 if k < 7 else 60, 5 if team == "away" else 54
                )
    data = analytics.analyse(d, [])
    result = analyst.ask(data, "Show our left flank overloads")
    assert result["links"][0]["frame"] == 4
    assert analyst.ask(data, "Where are our gaps?")["links"]
    assert analyst.ask(data, "When did we lose possession in dangerous areas?")["links"]
    data["directions"] = {}
    assert not analyst.ask(data, "Show our left flank overloads")["links"]


def test_scoring_separates_ball_and_player_switches():
    from scripts.bench_replay import score

    p = dict(u=0.2, v=0.3, state="observed")
    frames = [dict(points={"P1": p, "ball": p}), dict(points={"P2": p})]
    truth = {
        "0": {"1": [0.2, 0.3], "ball": [0.2, 0.3]},
        "1": {"1": [0.2, 0.3], "ball": [0.2, 0.3]},
    }
    result = score(frames, truth)
    assert result["people"]["switches"] == 1
    assert result["ball"]["recall"] == 0.5
