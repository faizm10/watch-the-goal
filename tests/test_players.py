"""Synthetic evidence. No video, network or local model required."""

import pytest

from watch_the_goal.replay import analytics, players, tracking
from watch_the_goal.replay.jobs import ReplayJobs


def match():
    frames = []
    for i in range(12):
        pts = {}
        for pid, x, y in [
            ("A", 15 + i * 1.5, 20),
            ("B", 16, 28),
            ("C", 34, 20),
            ("ball", 16, 28),
        ]:
            pts[pid] = dict(x=x, y=y, state="observed", confidence=None)
        frames.append(dict(t=i / 5, segment=1, mapped=True, points=pts))
    return dict(
        version=1,
        frames=frames,
        source={"name": "Fixture", "start": 0},
        directions={"1": 1},
        fps=5,
        roster={
            "A": dict(team="home", role="player"),
            "B": dict(team="home", role="player"),
            "C": dict(team="away", role="player"),
            "ball": dict(team=None, role="ball"),
        },
    )


def edit(action, track="A", frame=0, **attrs):
    return dict(action=action, track=track, frame=frame, **attrs)


def profile(key=None):
    return edit(
        "profile",
        profile=key,
        name="Alex",
        number="07",
        position="Full-back",
        team="home",
        date="2026-03-15",
    )


def test_playhead_snapshots_and_sprint_reset():
    d = match()
    del d["frames"][4]["points"]["A"]
    # One cut removes the interval from frame 8 to frame 9.
    for frame in d["frames"][9:]:
        frame["segment"] = 2
    result = players.movement(analytics.analyse(d, []), "A")
    rows = result["series"]
    assert rows[0]["distance"] is None
    assert rows[3]["counts"]["sprints"] == 1
    assert rows[4]["distance"] == rows[5]["distance"] == 4.5
    assert rows[-1]["counts"]["sprints"] == 2
    assert rows[-1]["peak"] == 7.5
    assert rows[-1]["counts"]["seen"] == 11
    assert rows[-1]["counts"]["steps"] == 8
    assert sum(result["heat"]) == sum(rows[-1]["zones"]) == 11
    assert len([e for e in result["moments"] if e["label"] == "Sprint"]) == 2


def test_unmapped_time_counts_separately():
    d = match()
    for f in d["frames"]:
        f.update(mapped=False, points={"A": dict(u=0.2, v=0.3, state="observed")})
    data = analytics.analyse(d, [])
    row = players.movement(data, "A")["series"][-1]
    assert row["counts"] == {"seen": 12}
    assert row["distance"] is None and row["peak"] is None
    assert not players.coach(data, "A", 8, "How did I perform?")["links"]


def test_reviewed_only_outcomes_and_actor():
    edits = [
        edit("event", frame=i, kind=kind, actor="A", status="confirmed")
        for i, kind in enumerate(
            ["pass", "touch", "incomplete pass", "turnover", "interception"]
        )
    ]
    data = analytics.analyse(match(), edits)
    result = players.movement(data, "A")
    assert result["series"][1]["counts"]["confirmed pass"] == 1
    assert "confirmed incomplete pass" not in result["series"][1]["counts"]
    final = result["series"][-1]["counts"]
    for k in ("confirmed incomplete pass", "confirmed touch", "interception"):
        assert final[k] == 1
    assert "confirmed pass" not in players.movement(data, "B")["series"][-1]["counts"]
    with pytest.raises(ValueError, match="other pass"):
        analytics.analyse(
            match(),
            edits
            + [edit("event", kind="incomplete pass", status="confirmed", actor="A")],
        )
    rejected = analytics.analyse(
        match(), edits + [edit("event", frame=3, kind="turnover", status="rejected")]
    )
    assert "turnover" not in players.movement(rejected, "A")["series"][-1]["counts"]


def test_reconnection_keeps_gaps_and_review_evidence():
    raw = match()
    raw["roster"]["D"] = dict(role="player", team="home")
    for f in raw["frames"][5:]:
        f["points"]["D"] = f["points"].pop("A")
    data = analytics.analyse(
        raw,
        [
            edit("bookmark", "D", 7),
            edit("event", frame=6, actor="D", kind="touch", status="confirmed"),
            edit("join", other="D"),
        ],
    )
    assert "D" not in data["roster"] and data["bookmarks"]["A"] == [7]
    assert "speed" not in data["frames"][5]["points"]["A"]
    assert data["frames"][5]["points"]["A"]["fragment"] == "D"
    assert players.movement(data, "A")["series"][-1]["counts"]["confirmed touch"] == 1
    with pytest.raises(ValueError, match="same frame"):
        analytics.analyse(match(), [edit("join", other="B")])
    with pytest.raises(ValueError, match="unlinked"):
        analytics.analyse(match(), [profile("a" * 32), edit("join", "B", other="A")])


@pytest.mark.parametrize(
    "field,value",
    [
        ("number", "abcd"),
        ("team", "club"),
        ("position", "staff"),
        ("date", "wrong"),
        ("name", " "),
    ],
)
def test_invalid_profile(field, value):
    with pytest.raises(ValueError):
        analytics.analyse(match(), [{**profile("b" * 32), field: value}])


def test_history_across_matches_persistent_role_and_undo(tmp_path):
    for key in ("1" * 32, "2" * 32):
        folder = tmp_path / "replays" / key
        folder.mkdir(parents=True)
        raw = match()
        raw["source"]["name"] = "Match " + key[0]
        tracking.write(folder / "tracks.json", raw)
        tracking.write(folder / "job.json", dict(id=key, status="ready", revision=0))
    jobs = ReplayJobs(tmp_path)
    first = jobs.result("1" * 32, profile(), 0)
    key = first["roster"]["A"]["profile"]
    jobs.result("1" * 32, edit("bookmark", frame=4), 1)
    second = {
        **profile(key),
        "team": "away",
        "position": "Winger",
        "date": "2026-04-01",
    }
    jobs.result("2" * 32, second, 0)
    with pytest.raises(ValueError, match="already"):
        jobs.result("2" * 32, {**second, "track": "C"}, 1)
    jobs.close()
    jobs = ReplayJobs(tmp_path)
    history = jobs.history(key)
    assert [row["source"] for row in history] == ["Match 2", "Match 1"]
    assert history[1]["player"]["position"] == "Full-back"
    assert history[1]["bookmarks"] == [4]
    jobs.result("2" * 32, "undo", 1)
    assert len(jobs.history(key)) == 1
    jobs.result("1" * 32, edit("unlink"), 2)
    assert not jobs.profiles()
    jobs.close()


def test_coach_uses_earlier_samples_and_no_generated_evidence():
    class Planner:
        model = "test"

        def plan(self, question, schema):
            assert "movement" in schema["properties"]["tool"]["enum"]
            return {"tool": "turnovers", "answer": "untrusted"}

    data = analytics.analyse(
        match(),
        [edit("event", frame=8, actor="A", kind="turnover", status="confirmed")],
    )
    early = players.coach(
        data, "A", 6, "Show me moments when I lost possession", Planner()
    )
    assert early["provider"].startswith("Offline") and not early["links"]
    late = players.coach(
        data, "A", 9, "Show me moments when I lost possession", Planner()
    )
    assert [e["frame"] for e in late["links"]] == [8]
    assert "untrusted" not in str(late)
    for question in [
        "How did I perform?",
        "Where could I improve my positioning?",
        "Was I providing enough passing options?",
        "How effective were my off-ball movements?",
        "What should I work on before my next match?",
    ]:
        response = players.coach(data, "A", 9, question)
        assert response["links"] and all(
            e["frame"] <= 9 and e["track"] == "A" for e in response["links"]
        )
    with pytest.raises(ValueError):
        players.coach(data, "ball", 9, "Support runs")
    with pytest.raises(ValueError):
        players.coach(data, "A", 12, "Support runs")


def test_reviewed_position_survives_video_recalibration():
    d = match()
    d["source"]["model"] = "mock"
    d["frames"][0]["points"]["A"].update(u=0.1, v=0.2)
    mapping = edit(
        "map",
        direction="right",
        pairs=[[0, 0, 0, 0], [1, 0, 1, 0], [1, 1, 1, 1], [0, 1, 0, 1]],
    )
    result = analytics.analyse(d, [edit("place", x=17, y=25), mapping])
    point = result["frames"][0]["points"]["A"]
    assert (point["x"], point["y"], point["u"], point["v"]) == (17, 25, 0.1, 0.2)


def test_near_threshold_speed_does_not_round_up_to_sprint():
    d = match()
    for i, frame in enumerate(d["frames"]):
        frame["points"]["A"]["x"] = 15 + i * 6.999 / d["fps"]
    data = analytics.analyse(d, [])
    final = players.movement(data, "A")["series"][-1]
    assert final["counts"].get("sprints", 0) == data["stats"]["A"]["sprints"] == 0
    assert final["distance"] == round(data["stats"]["A"]["distance"], 3)


def test_involvement_requires_relevant_context():
    d = match()
    d["directions"] = {}
    d["roster"]["C"]["team"] = None
    data = analytics.analyse(d, [])
    counts = players.movement(data, "A")["series"][-1]["counts"]
    assert counts["known"] == 12
    assert not {"off", "directional", "contested"}.intersection(counts)
    unknown = players.movement(data, "C")["series"][-1]["counts"]
    assert "known" not in unknown


def test_coach_grounded_spacing_practice_and_defence():
    data = analytics.analyse(match(), [])
    positioning = players.coach(data, "A", 10, "Where could I improve my positioning?")
    training = players.coach(data, "A", 10, "What should I work on next?")
    assert "nearest visible opponent" in positioning["links"][0]["label"]
    assert (
        "passing" in training["links"][0]["label"]
        or "triangle" in training["links"][0]["label"]
    )
    d = match()
    for frame in d["frames"]:
        frame["points"]["C"].update(x=17, y=28)
    defence = players.coach(
        analytics.analyse(d, []), "C", 4, "How did I contribute defensively?"
    )
    assert defence["topic"] == "defending"
    assert "1.0 s within 3 m" in defence["links"][0]["label"]
