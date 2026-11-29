import json
import threading
import urllib.error
import urllib.request

import pytest

from watch_the_goal import writer
from watch_the_goal.app import App
from watch_the_goal.project import Project, ProjectError
from watch_the_goal.server import make_server


def _freeze(clip):
    return next(e for e in clip["plan"]["effects"] if e["type"] == "freeze")


def test_a_trim_from_chat_moves_the_hold_and_is_saved(tmp_path, media, monkeypatch):
    app = App(tmp_path / "ws")
    app.import_paths([str(media["sixty"])])
    clip = app.project.reel()[0]
    clip["anchor"] = 2.0
    app.project.set_style("hype")
    seen = {}

    def fake(provider, prompt, **kwargs):
        seen["prompt"] = prompt
        assert provider == "claude" and kwargs["schema"] is None
        return json.dumps({"say": "Cut the start.", "edits": [{"op": "trim", "n": 1, "cut_start": 0.5}]})

    monkeypatch.setattr(writer, "complete", fake)
    out = app.chat("claude", "start the first clip half a second later")
    src = app.project.sources[0]
    assert src["name"] not in seen["prompt"] and src["path"] not in seen["prompt"]
    assert "2.0" in seen["prompt"]
    clip = app.project.reel()[0]
    assert clip["start"] == pytest.approx(0.5, abs=0.02)
    assert _freeze(clip)["at"] == pytest.approx(1.5, abs=0.05)
    assert out["edits"][0]["id"] == clip["id"]
    saved = Project(app.project.workspace).reel()[0]
    assert saved["start"] == pytest.approx(0.5, abs=0.02)
    assert _freeze(saved)["at"] == pytest.approx(1.5, abs=0.05)


def test_a_hold_request_turns_cinema_on_and_sticks(tmp_path, media, monkeypatch):
    app = App(tmp_path / "ws")
    app.import_paths([str(media["sixty"])])

    def fake(provider, prompt, **kwargs):
        return '```json\n{"say":"Held the finish.","edits":[{"op":"hold","n":1,"at":1.2,"hold":1.1}]}\n```'

    monkeypatch.setattr(writer, "complete", fake)
    out = app.chat("openai", "hold 1.2 seconds in")
    assert app.project.settings["style"] == "cinematic"
    assert "Cinema is on" in out["say"]
    freeze = _freeze(app.project.reel()[0])
    assert freeze["at"] == pytest.approx(1.2)
    assert freeze["hold"] == pytest.approx(1.1)
    assert freeze["edited"] is True
    saved = _freeze(Project(app.project.workspace).reel()[0])
    assert saved["at"] == pytest.approx(1.2) and saved["edited"] is True


def test_a_bad_clip_number_does_not_block_the_other_edit(tmp_path, media, monkeypatch):
    app = App(tmp_path / "ws")
    app.import_paths([str(media["sixty"])])

    def fake(provider, prompt, **kwargs):
        return json.dumps({"say": "Dropped it.", "edits": [
            {"op": "status", "n": 9, "status": "skipped"},
            {"op": "status", "n": 1, "status": "candidate"},
        ]})

    monkeypatch.setattr(writer, "complete", fake)
    out = app.chat("claude", "take clip 1 out")
    assert "isn't in the list" in out["say"]
    assert app.project.reel() == []
    assert app.project.clips[out["edits"][0]["id"]]["status"] == "candidate"


def test_the_next_turn_remembers_the_chat_and_a_blank_message_does_not_ask(tmp_path, media, monkeypatch):
    app = App(tmp_path / "ws")
    app.import_paths([str(media["sixty"])])
    prompts = []

    def fake(provider, prompt, **kwargs):
        prompts.append(prompt)
        return json.dumps({"say": "Ok.", "edits": []})

    monkeypatch.setattr(writer, "complete", fake)
    app.chat("claude", "leave it")
    app.chat("claude", "now the second one")
    assert "leave it" in prompts[1]
    with pytest.raises(ProjectError):
        app.chat("claude", " ")
    with pytest.raises(ProjectError):
        app.chat("gemini", "trim it")
    assert len(prompts) == 2


def test_chat_sets_a_caption_and_aims_the_zoom_at_the_other_end(tmp_path, media, monkeypatch):
    app = App(tmp_path / "ws")
    app.import_paths([str(media["sixty"])])
    clip = app.project.reel()[0]
    clip["anchor"] = 1.5
    app.project.set_goal_areas(clip["source_id"], [{"x": 0.05, "y": 0.4, "w": 0.2, "h": 0.2}])
    app.project.set_style("hype")

    def fake(provider, prompt, **kwargs):
        assert "left goal" in prompt
        assert "aim" in kwargs["system"] and "caption" in kwargs["system"]
        return json.dumps({"say": "Captioned it and zoomed the other end.", "edits": [
            {"op": "caption", "n": 1, "text": "1-0 for naanstp"},
            {"op": "effect", "n": 1, "type": "zoom", "aim": "other", "scale": 1.5},
        ]})

    monkeypatch.setattr(writer, "complete", fake)
    out = app.chat("claude", "add a caption saying 1-0 for naanstp and zoom the other goal")
    clip = app.project.reel()[0]
    assert clip["caption"] == "1-0 for naanstp"
    title = next(e for e in clip["plan"]["effects"] if e["type"] == "text")
    assert title["text"] == "1-0 for naanstp" and title["on"] is True and title["edited"] is True
    zoom = next(e for e in clip["plan"]["effects"] if e["type"] == "zoom")
    assert zoom["on"] is True and zoom["target"]["x"] > 0.5
    assert zoom["scale"] == pytest.approx(1.5)
    assert out["say"].startswith("Captioned")
    saved = Project(app.project.workspace).reel()[0]
    assert saved["caption"] == "1-0 for naanstp"
    assert next(e for e in saved["plan"]["effects"] if e["type"] == "zoom")["target"]["x"] > 0.5
    app.project.undo()  # the zoom
    assert next(e for e in app.project.reel()[0]["plan"]["effects"] if e["type"] == "zoom")["on"] is not True
    app.project.undo()  # the title
    app.project.undo()  # the caption
    assert app.project.reel()[0].get("caption", "") == ""


def test_chat_sets_the_score_and_title_and_turns_recap_on(tmp_path, media, monkeypatch):
    app = App(tmp_path / "ws")
    app.import_paths([str(media["sixty"])])

    def fake(provider, prompt, **kwargs):
        assert "Scoreboard: none" in prompt
        assert "score" in kwargs["system"]
        return json.dumps({"say": "Set the score.", "edits": [
            {"op": "score", "away": "Naanstp", "score": "1-0"},
            {"op": "title", "text": "Worker vs Naanstp"},
            {"op": "effect", "n": 1, "type": "speed", "on": True, "from": 0.4, "to": 1.2, "rate": 0.5},
        ]})

    monkeypatch.setattr(writer, "complete", fake)
    out = app.chat("claude", "put 1-0 for naanstp on it and slow the finish")
    assert app.project.settings["template"] == "recap"
    assert app.project.settings["title"] == "Worker vs Naanstp"
    assert app.project.sources[0]["scoreboard"]["away"] == "Naanstp"
    assert app.project.sources[0]["scoreboard"]["score"] == "1-0"
    speed = next(e for e in app.project.reel()[0]["plan"]["effects"] if e["type"] == "speed")
    assert speed["on"] is True and speed["rate"] == pytest.approx(0.5)
    assert speed["from"] == pytest.approx(0.4) and speed["to"] == pytest.approx(1.2)
    assert "Recap is on" in out["say"]
    saved = Project(app.project.workspace)
    assert saved.settings["title"] == "Worker vs Naanstp"
    assert saved.sources[0]["scoreboard"]["score"] == "1-0"


def test_chat_route_applies_the_edit(tmp_path, media, monkeypatch):
    app = App(tmp_path / "ws")
    app.import_paths([str(media["sixty"])])
    monkeypatch.setattr(
        writer, "complete",
        lambda *a, **k: json.dumps({"say": "Out.", "edits": [{"op": "status", "n": 1, "status": "candidate"}]}),
    )
    srv = make_server(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        page = urllib.request.urlopen(base + "/").read()
        assert b'id="chat-input"' in page and b"data-write" not in page
        req = urllib.request.Request(
            base + "/api/chat", data=json.dumps({"provider": "claude", "message": "take it out"}).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        body = json.load(urllib.request.urlopen(req))
        assert body["say"] == "Out."
        assert app.project.reel() == []
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(urllib.request.Request(
                base + "/api/chat", data=b'{"provider":"claude","message":" "}',
                headers={"Content-Type": "application/json"}, method="POST",
            ))
        assert err.value.code == 400
    finally:
        srv.shutdown()
