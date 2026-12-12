import json
import threading
import urllib.error
import urllib.request

import pytest

from watch_the_goal.app import App
from watch_the_goal.server import make_server


@pytest.fixture
def server(tmp_path):
    srv = make_server(App(tmp_path / "ws"), "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def call(url, method="GET", body=None, headers=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    return urllib.request.urlopen(req)


def test_ui_and_state(server):
    assert b"Watch the Goal" in call(server + "/").read()
    state = json.load(call(server + "/api/state"))
    assert state["sources"] == [] and state["clips"] == []


def test_import_range_requests_and_clip_edits(server, media):
    res = json.load(call(server + "/api/import", "POST", {"paths": [str(media["sixty"])]}))
    src = res["added"][0]
    size = media["sixty"].stat().st_size

    part = call(server + f"/media/{src['id']}", headers={"Range": "bytes=100-199"})
    assert part.status == 206
    assert part.headers["Content-Range"] == f"bytes 100-199/{size}"
    assert part.read() == media["sixty"].read_bytes()[100:200]

    clip = json.load(call(server + "/api/state"))["clips"][0]
    edited = json.load(call(server + f"/api/clips/{clip['id']}", "PATCH", {"start": -3, "end": 2}))["clip"]
    assert (edited["start"], edited["end"]) == (0, 2)

    jpg = call(server + f"/api/sources/{src['id']}/frame?t=1").read()
    assert jpg[:2] == b"\xff\xd8"


def test_errors_come_back_as_json(server):
    with pytest.raises(urllib.error.HTTPError) as err:
        call(server + "/api/clips/clip_nope", "PATCH", {"status": "kept"})
    assert err.value.code == 400
    assert "Unknown clip" in json.load(err.value)["error"]


def test_ai_keys_stay_in_memory_and_never_come_back(server, tmp_path):
    state = json.load(call(server + "/api/state"))
    assert state["reel_signature"]
    gemini = next(w for w in state["writers"] if w["id"] == "gemini")
    assert gemini["pasted"] is False and gemini["login_command"] == ""
    rows = json.load(call(server + "/api/ai/key", "POST", {"provider": "gemini", "key": "g-secret-123"}))["writers"]
    gemini = next(w for w in rows if w["id"] == "gemini")
    assert gemini["ready"] and gemini["pasted"] and gemini["via"] == "key"
    assert "g-secret-123" not in json.dumps(rows)
    saved = tmp_path / "ws" / "project.json"
    assert not saved.exists() or "g-secret-123" not in saved.read_text()
    rows = json.load(call(server + "/api/ai/key", "POST", {"provider": "gemini", "key": ""}))["writers"]
    assert next(w for w in rows if w["id"] == "gemini")["pasted"] is False
    with pytest.raises(urllib.error.HTTPError) as err:
        call(server + "/api/ai/key", "POST", {"provider": "gemini", "key": "two words"})
    assert err.value.code == 400


def test_sign_in_starts_the_cli_or_says_what_to_run(server, monkeypatch):
    from watch_the_goal import writer

    started = []
    monkeypatch.setattr(writer.shutil, "which", lambda name: None)
    res = json.load(call(server + "/api/ai/login", "POST", {"provider": "claude"}))
    assert res["started"] is False and res["command"] == "claude auth login"

    monkeypatch.setattr(writer.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(writer.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    res = json.load(call(server + "/api/ai/login", "POST", {"provider": "openai"}))
    assert res["started"] is True and res["command"] == "codex login"
    assert started[0][0] == ["/usr/bin/codex", "login"]
    assert started[0][1]["stdin"] == writer.subprocess.DEVNULL and started[0][1]["start_new_session"]

    with pytest.raises(urllib.error.HTTPError) as err:
        call(server + "/api/ai/login", "POST", {"provider": "gemini"})
    assert err.value.code == 400


def test_sign_in_refuses_other_sites(server, monkeypatch):
    from watch_the_goal import writer

    monkeypatch.setattr(writer.subprocess, "Popen", lambda *a, **k: pytest.fail("must not start"))
    for headers in ({"Origin": "https://evil.example"}, {"Content-Type": "text/plain"}):
        with pytest.raises(urllib.error.HTTPError) as err:
            call(server + "/api/ai/login", "POST", {"provider": "claude"}, headers=headers)
        assert err.value.code == 400
