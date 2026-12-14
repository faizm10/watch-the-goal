"""One fresh replay per process. Optionally score sparse, exhaustively labelled frames."""

import argparse
import json
import math
import platform
import tempfile
import time
from pathlib import Path

from watch_the_goal.replay.jobs import ReplayJobs


def score(frames, truth, radius=0.025):
    """Greedy nearest matches in normalized video coordinates on labelled frames only."""
    result = {}
    for ball in [False, True]:
        tp = fp = fn = switches = links = 0
        previous = {}
        last = None
        for i in sorted(map(int, truth)):
            labels = {k: v for k, v in truth[str(i)].items() if (k == "ball") == ball}
            predictions = {
                k: [v["u"], v["v"]]
                for k, v in frames[i]["points"].items()
                if (k == "ball") == ball and v.get("state") == "observed" and "u" in v
            }
            pairs = sorted(
                (math.dist(a, b), x, y)
                for x, a in labels.items()
                for y, b in predictions.items()
            )
            matched = {}
            for dist, x, y in pairs:
                if dist <= radius and x not in matched and y not in matched.values():
                    matched[x] = y
                    if last == i - 1 and x in previous:
                        links += 1
                        switches += int(previous[x] != y)
            tp += len(matched)
            fp += len(predictions) - len(matched)
            fn += len(labels) - len(matched)
            previous, last = matched, i
        result["ball" if ball else "people"] = dict(
            tp=tp,
            fp=fp,
            fn=fn,
            precision=tp / (tp + fp) if tp + fp else None,
            recall=tp / (tp + fn) if tp + fn else None,
            switches=switches,
            adjacent_matches=links,
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument(
        "--model", choices=["rfdetr-nano", "yolox"], default="rfdetr-nano"
    )
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--seconds", type=int, default=7)
    parser.add_argument("--labels", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as workspace:
        jobs = ReplayJobs(workspace)
        t = time.perf_counter()
        with args.video.open("rb") as fh:
            job = jobs.upload(
                fh,
                args.video.stat().st_size,
                args.video.name,
                args.model,
                args.start,
                args.seconds,
            )
        jobs.pool.submit(lambda: None).result()
        if jobs.list()[0]["status"] != "ready":
            raise SystemExit(jobs.list()[0]["message"])
        d = jobs.result(job["id"])
        elapsed = time.perf_counter() - t
        jobs.close()
    rows = d["frames"]
    report = dict(
        seconds=elapsed,
        samples=len(rows),
        samples_per_second=len(rows) / elapsed,
        detector_median_ms=d["source"]["inference_ms"],
        ball_samples=sum("ball" in f["points"] for f in rows),
        person_samples=sum(len(f["points"]) - ("ball" in f["points"]) for f in rows),
    )
    if args.labels:
        report["scores"] = score(rows, json.loads(args.labels.read_text()))
    if platform.system() in ("Linux", "Darwin"):
        import resource

        report["peak_python_MiB"] = resource.getrusage(
            resource.RUSAGE_SELF
        ).ru_maxrss / (2**20 if platform.system() == "Darwin" else 1024)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
