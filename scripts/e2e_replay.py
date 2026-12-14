"""Real Metrica replay, optional Ollama + local video. Temporary workspace only."""

import argparse
import json
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from watch_the_goal.app import App
from watch_the_goal.media import probe
from watch_the_goal.server import make_server


def run(page, base, args):
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def shot(name):
        page.screenshot(path=args.out / (name + ".png"), full_page=True)

    def result():
        key = page.url.split("#")[-1]
        return page.request.get(base + "/api/replay/result?id=" + key).json()

    def download(selector):
        page.click("#export")
        with page.expect_download(timeout=60000) as event:
            page.click(selector)
        target = args.out / event.value.suggested_filename
        event.value.save_as(target)
        return target

    page.goto(base)
    page.click('a[href="/replay"]')
    expect(page.locator("#intro")).to_be_visible()
    shot("welcome")
    start = time.perf_counter()
    page.click("#demo")
    expect(page.locator("#work")).to_be_visible(timeout=120000)
    print("Import to display (s)", round(time.perf_counter() - start, 2))
    d = result()
    assert d["source"]["revision"] and len(d["frames"]) == 2250
    shot("match")
    page.click("#play")
    page.wait_for_function("Number(document.querySelector('#seek').value)>5")
    rate = page.evaluate("""async () => {
      const times=[];
      for(let i=0;i<65;i++)times.push(await new Promise(requestAnimationFrame));
      const ms=times.slice(1).map((t,i)=>t-times[i]).sort((a,b)=>a-b);
      return {animationHz:64000/(times[64]-times[0]), p95FrameMs:ms[60]};
    }""")
    page.click("#play")
    index = int(page.input_value("#seek"))
    page.click("#next")
    assert int(page.input_value("#seek")) == index + 1
    print("Playback", rate)
    player = "H2"
    page.select_option("#track", player)
    for mode in (
        "player",
        "home",
        "away",
        "options",
        "shape",
        "passes",
        "control",
        "play",
    ):
        page.select_option("#layer", mode)
        if mode in ("passes", "player", "shape"):
            shot(mode)
    page.click('[data-tab="events"]')
    page.select_option("#filter", "pass")
    page.locator("#list .time").first.click()
    page.get_by_role("button", name="Confirm", exact=True).first.click()
    expect(page.locator("#list .entry").first).to_contain_text("confirmed")
    assert any(e["status"] == "confirmed" for e in result()["events"])
    page.click("#openReview")
    page.click("#undo")
    expect(page.locator("#undo")).to_be_disabled()
    page.click('[data-tab="ask"]')
    if args.ollama:
        page.check("#ollama")
    page.fill("#prompt", "Who covered the most ground?")
    page.click("#send")
    expect(page.locator("#answer button").first).to_be_visible(timeout=60000)
    answer = page.inner_text("#answer")
    print(answer)
    if args.ollama:
        assert "Ollama ·" in answer
    top = max(d["stats"], key=lambda pid: d["stats"][pid]["distance"])
    assert top in answer
    page.locator("#answer button").first.click()
    assert int(page.input_value("#seek")) == d["stats"][top]["peak_frame"]
    shot("analyst")
    page.set_viewport_size({"width": 390, "height": 844})
    shot("mobile")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.set_viewport_size({"width": 1440, "height": 900})
    assert "Metrica Sports" in download("#summary").read_text()
    assert json.loads(download("#json").read_text())["version"] == 1
    if args.parquet:
        import pyarrow.parquet as pq

        table = pq.read_table(download("#parquet"))
        assert table.num_rows == sum(len(f["points"]) for f in d["frames"])
        print("Parquet observations", table.num_rows)
    if args.video:
        page.click("#add")
        page.set_input_files("#file", args.video)
        page.fill("#seconds", "7")
        page.select_option("#model", args.model)
        start = time.perf_counter()
        page.click("#submit")
        expect(page.locator("#camera")).to_be_visible(timeout=120000)
        page.wait_for_function("document.querySelector('video').readyState>=2")
        elapsed = time.perf_counter() - start
        d = result()
        print(
            "Upload to display (s), samples/s, median detector ms",
            elapsed,
            len(d["frames"]) / elapsed,
            d["source"]["inference_ms"],
        )
        assert len(d["frames"]) > 5 and d["source"]["model"] == args.model
        page.click("#play")
        page.wait_for_function("document.querySelector('video').currentTime>0.8")
        page.click("#play")
        now = page.locator("video").evaluate("v=>v.currentTime")
        assert abs(now - int(page.input_value("#seek")) / d["fps"]) < 0.25
        shot("camera")
        page.click("#openReview")
        page.click("#map")
        # Geometry plumbing only. Never report these arbitrary correspondences as measurements.
        for x, y in [(0.15, 0.25), (0.85, 0.25), (0.85, 0.8), (0.15, 0.8)]:
            for selector in ("#overlay", "#pitch"):
                box = page.locator(selector).bounding_box()
                page.locator(selector).click(
                    position={"x": x * box["width"], "y": y * box["height"]}
                )
        page.click("#apply")
        expect(page.locator("#undo")).to_be_enabled()
        assert any(f["mapped"] for f in result()["frames"])
        page.click("#undo")
        expect(page.locator("#undo")).to_be_disabled()
        assert not any(f["mapped"] for f in result()["frames"])
        page.locator("#seek").press("Home")
        clip = download("#clip")
        info = probe(clip)
        assert abs(info.duration - min(5, probe(args.video).duration)) < 0.15
        subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", str(clip), "-f", "null", "-"],
            check=True,
        )
        print(
            "Clip",
            info.duration,
            info.width,
            info.height,
            info.video_codec,
            info.audio_codec,
        )
    assert not errors, errors
    print("Replay checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path)
    parser.add_argument(
        "--model", default="rfdetr-nano", choices=["rfdetr-nano", "yolox"]
    )
    parser.add_argument("--ollama", action="store_true")
    parser.add_argument("--parquet", action="store_true")
    parser.add_argument("--out", type=Path, default=Path("bench/replay-ui"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as workspace, sync_playwright() as p:
        srv = make_server(App(Path(workspace)), "127.0.0.1", 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            browser = p.chromium.launch()
            run(
                browser.new_page(viewport={"width": 1440, "height": 900}),
                f"http://127.0.0.1:{srv.server_port}",
                args,
            )
        finally:
            srv.shutdown()
            srv.server_close()
