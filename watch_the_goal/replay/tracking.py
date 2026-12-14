"""Replay v1. Sparse observations, metres from top left. Absent keys mean missing."""

import csv
import hashlib
import json
import math
import urllib.request

from ..vision.models import sha256_of

REVISION = "e706dd506b360d69d9d123d5b8026e7294b13996"
HASHES = {
    "Home": "0a3d0eff7785950379c587d3597b86a2d91c2492281b4652e1abb97c99b6b364",
    "Away": "0a3df68a92af0290ede472e62de3b6489ddee29223da09bdf0cf76c8e0ab0618",
}
TEAMS = ("home", "away")
BALL = "ball"


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(data, allow_nan=False, separators=(",", ":")), encoding="utf8"
    )
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def sample_files(root, progress):
    for i, (side, digest) in enumerate(HASHES.items()):
        file = root / (side + ".csv")
        if file.exists() and sha256_of(file) == digest:
            continue
        url = (
            f"https://raw.githubusercontent.com/metrica-sports/sample-data/{REVISION}/"
            f"data/Sample_Game_1/Sample_Game_1_RawTrackingData_{side}_Team.csv"
        )
        tmp = file.with_suffix(".part")
        check = hashlib.sha256()
        try:
            with (
                urllib.request.urlopen(url, timeout=25) as response,
                tmp.open("wb") as out,
            ):
                while chunk := response.read(1 << 20):
                    out.write(chunk)
                    check.update(chunk)
                    if out.tell() > 40 << 20:
                        raise ValueError("Unexpected Metrica file size.")
                    progress(
                        0.41 * (i + min(1, out.tell() / 32e6)),
                        f"Downloading {side} tracking",
                    )
            if check.hexdigest() != digest:
                raise ValueError("Metrica checksum mismatch. Retry the download.")
            tmp.replace(file)
        finally:
            tmp.unlink(missing_ok=True)
    return [root / (s + ".csv") for s in HASHES]


def metrica(files, start, seconds):
    fps = 5 if not seconds or seconds > 600 else 25
    stride = 25 // fps
    frames, roster = [], {BALL: dict(team=None, role=BALL)}
    for side, path in zip(TEAMS, files):
        with path.open(encoding="utf8") as source:
            reader = csv.reader(source)
            next(reader)
            numbers = next(reader)
            columns = next(reader)
            ids = [side[0].upper() + n for n in numbers[3:-2:2]] + [BALL]
            if len(columns) != 3 + 2 * len(ids) or columns[-2] != "Ball":
                raise ValueError("Expected Metrica paired tracking columns.")
            j = 0
            for row in reader:
                index = int(row[1]) - 1 - start * 25
                if index < 0:
                    continue
                if seconds and index >= seconds * 25:
                    break
                if index != j or len(row) != len(columns):
                    raise ValueError("Metrica frames out of sequence.")
                j += 1
                if index % stride:
                    continue
                slot = index // stride
                t = float(row[2])
                if side == "home":
                    frames.append(
                        dict(
                            t=slot / fps,
                            source_t=t,
                            segment=int(row[0]),
                            points={},
                            mapped=True,
                        )
                    )
                if (
                    slot >= len(frames)
                    or t != frames[slot]["source_t"]
                    or int(row[0]) != frames[slot]["segment"]
                ):
                    raise ValueError("Team clocks do not match.")
                for k, pid in enumerate(ids):
                    x, y = map(float, row[3 + 2 * k : 5 + 2 * k])
                    if not math.isfinite(x + y):
                        continue
                    if pid != BALL:
                        roster[pid] = dict(
                            team=side,
                            role="keeper" if k == 0 else "player",
                            assignment="provider",
                            role_source="column assumption",
                        )
                    frames[slot]["points"][pid] = dict(
                        x=round(105 * x, 4),
                        y=round(68 * y, 4),
                        state="observed",
                        confidence=None,
                    )
            if not j or (seconds and j != seconds * 25):
                raise ValueError("Window exceeds the sample. Choose an earlier start.")
    # Direction is inferred per period from the relative positions of the two teams.
    directions = {}
    for f in frames:
        key = str(f["segment"])
        if key in directions:
            continue
        xs = [
            [p["x"] for pid, p in f["points"].items() if roster[pid]["team"] == s]
            for s in TEAMS
        ]
        if min(map(len, xs)) >= 7:
            directions[key] = (
                1 if sum(xs[0]) / len(xs[0]) < sum(xs[1]) / len(xs[1]) else -1
            )
    return dict(
        version=1,
        fps=fps,
        roster=roster,
        frames=frames,
        directions=directions,
        source=dict(
            name="Metrica Sports · Game 1",
            revision=REVISION,
            sha256=HASHES,
            start=start,
            provider_visibility="unspecified",
        ),
    )


def parquet(data, target):
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        raise ValueError(
            "Restart with uv run --extra replay watch-the-goal for Parquet."
        ) from None
    schema = pa.schema(
        [
            ("frame", pa.int32()),
            ("t", pa.float64()),
            ("segment", pa.int32()),
            ("track", pa.string()),
            ("team", pa.string()),
            ("role", pa.string()),
            ("state", pa.string()),
            ("fragment", pa.string()),
            ("jersey_estimate", pa.string()),
            ("confidence", pa.float32()),
            ("x", pa.float32()),
            ("y", pa.float32()),
            ("u", pa.float32()),
            ("v", pa.float32()),
        ],
        metadata={
            b"replay": json.dumps(
                {
                    k: data[k]
                    for k in (
                        "version",
                        "fps",
                        "source",
                        "roster",
                        "directions",
                        "edits",
                    )
                }
            ).encode(),
            b"frame_count": str(len(data["frames"])).encode(),
            b"coordinates": b"105x68 metres top left, u/v normalized camera. Absent = missing.",
        },
    )
    rows = []
    for i, f in enumerate(data["frames"]):
        for pid, p in f["points"].items():
            r = data["roster"][pid]
            rows.append(
                dict(
                    frame=i,
                    t=f["t"],
                    segment=f["segment"],
                    track=pid,
                    jersey_estimate=r.get("ocr", {}).get("value"),
                    team=r["team"],
                    role=r["role"],
                    **p,
                )
            )
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), target)
