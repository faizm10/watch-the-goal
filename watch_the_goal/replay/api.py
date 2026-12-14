"""Same-origin replay routes, isolated from the highlight editor's project."""

import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..vision import models
from . import analyst, players, tracking


def handle(handler):
    jobs = handler.replays
    url = urlparse(handler.path)
    query = parse_qs(url.query)

    def param(name, default=""):
        return query.get(name, [default])[0]

    host = handler.headers.get("Host", "")
    origin = handler.headers.get("Origin")
    if (
        urlparse("//" + host).hostname not in ("localhost", "127.0.0.1", "::1")
        or (origin and urlparse(origin).netloc != host)
        or handler.headers.get("Sec-Fetch-Site", "same-origin")
        not in ("same-origin", "none")
    ):
        raise ValueError("Replay is available only from the local app.")
    path = url.path.removeprefix("/api/replay/")
    if handler.command == "PUT" and path == "video":
        if handler.headers.get("X-Replay") != "1":
            raise ValueError("Use the replay uploader.")
        result = jobs.upload(
            handler.rfile,
            int(handler.headers.get("Content-Length", 0)),
            param("name"),
            param("model"),
            int(param("start")),
            int(param("seconds", "0")),
            param("ocr") == "1" if "ocr" in query else None,
        )
        return handler.send_json(result, 202)
    if handler.command == "POST":
        handler.require_same_origin()
        if not 0 < int(handler.headers.get("Content-Length", 0)) <= 8192:
            raise ValueError("Invalid request size.")
        body = handler.read_json()
        if not isinstance(body, dict):
            raise ValueError("Expected an object.")
        key = body.get("id")
        if path == "full":
            return handler.send_json(jobs.full(key), 202)
        if path == "sample":
            return handler.send_json(
                jobs.sample(body.get("start", 0), body.get("seconds", 90)), 202
            )
        if path == "cancel":
            return handler.send_json(jobs.cancel(key))
        if path == "retry":
            return handler.send_json(jobs.retry(key), 202)
        if path == "edit":
            return handler.send_json(jobs.result(key, body["edit"], body["revision"]))
        if path == "coach":
            planner = analyst.Ollama() if body.get("ollama") is True else None
            data = jobs.result(key)
            if data["revision"] != body.get("revision"):
                raise ValueError("Replay changed. Reload before asking.")
            return handler.send_json(
                players.coach(
                    data,
                    body.get("track"),
                    body.get("frame"),
                    body.get("question"),
                    planner,
                )
            )
        if path == "ask":
            planner = analyst.Ollama() if body.get("ollama") is True else None
            return handler.send_json(
                analyst.ask(jobs.result(key), body.get("question"), planner)
            )
        if path == "clip":
            with tempfile.TemporaryDirectory(dir=jobs.root) as tmp:
                file = Path(tmp) / "play.mp4"
                jobs.clip(key, body.get("start"), body.get("end"), file)
                return handler.send_file(file)
    if handler.command in ("GET", "HEAD"):
        key = param("id")
        if path == "ocr":
            return handler.send_json(
                dict(installed=models.model_path("jersey-crnn").is_file())
            )
        if path == "profiles":
            return handler.send_json(
                dict(profiles=jobs.profiles(), positions=players.POSITIONS)
            )
        if path == "history":
            return handler.send_json(jobs.history(param("profile")))
        if path == "player":
            data = jobs.result(key)
            return handler.send_json(
                dict(
                    revision=data["revision"], **players.movement(data, param("track"))
                )
            )
        if path == "jobs":
            return handler.send_json(
                [
                    {k: v for k, v in j.items() if k not in ("edits", "profiles")}
                    for j in jobs.list()
                ]
            )
        if path == "result":
            return handler.send_json(jobs.result(key))
        if path == "video":
            return handler.send_file(jobs.folder(key) / "preview.mp4")
        if path == "parquet":
            with tempfile.TemporaryDirectory(dir=jobs.root) as tmp:
                file = Path(tmp) / "tracks.parquet"
                tracking.parquet(jobs.result(key), file)
                return handler.send_file(file, "application/octet-stream")
    handler.send_error_json("Unknown replay action", 404)
