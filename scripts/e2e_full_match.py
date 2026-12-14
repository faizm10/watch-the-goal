"""Verify an existing long video job with automatic links, inside an isolated workspace."""

import argparse
import json
import os
import shutil
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from watch_the_goal.app import App
from watch_the_goal.media import probe
from watch_the_goal.server import make_server


def exercise(page, base, job, out):
    errors = []
    page.set_default_timeout(45000)
    page.on("pageerror", lambda error: errors.append(str(error)))
    key = job["id"]

    def seek(i):
        page.eval_on_selector(
            "#seek", "(e,i)=>{e.value=i;e.dispatchEvent(new Event('input'))}", i
        )

    def synced(i):
        page.wait_for_function(
            "t=>{const v=document.querySelector('video'); return v.readyState>=2 && !v.seeking && Math.abs(v.currentTime-t)<.1}",
            arg=i / fps,
        )

    def shot(name):
        page.screenshot(path=out / (name + ".png"), full_page=True)

    page.goto(base + "/replay#" + key)
    expect(page.locator("#identityOverview")).to_be_visible(timeout=60000)
    page.wait_for_function("document.querySelector('video').readyState>=2")
    fps = job["spec"]["fps"]
    duration = page.locator("video").evaluate("v=>v.duration")
    last = int(page.get_attribute("#seek", "max"))
    assert duration > 120 and 0 < duration - last / fps <= 1 / fps + 0.1
    print("Video", duration, "samples", last + 1, "fps", fps)
    shot("overview")
    page.click('[data-tab="players"]')
    page.fill("#search", "#")
    page.locator(".person").first.click()
    expect(page.locator("#personalExport")).to_be_enabled(timeout=30000)
    page.click("#follow")
    page.locator("#readings button").first.click()
    synced(int(page.input_value("#seek")))
    print("Selected", page.inner_text("#playerRole"), page.inner_text("#readings"))
    shot("number")
    page.click("#fix")
    links = page.locator("#linked option")
    n = links.count()
    assert n > 0
    page.select_option("#linked", index=n - 1)
    page.click("#inspectLink")
    i = int(page.input_value("#seek"))
    assert i / fps > 120
    synced(i)
    shot("late-link")
    page.click("#separate")
    expect(links).to_have_count(n - 1, timeout=45000)
    page.click("#undo")
    expect(links).to_have_count(n, timeout=45000)
    page.click("#openReview")
    seek(last)
    synced(last)
    page.click("#export")
    with page.expect_download(timeout=60000) as download:
        page.click("#clip")
    file = out / "late.mp4"
    download.value.save_as(file)
    assert abs(probe(file).duration - (duration - last / fps + 5)) < 0.18
    print("Late export verified at", last / fps)
    page.reload()
    expect(page.locator("#identityOverview")).to_be_visible(timeout=60000)
    page.set_viewport_size(dict(width=390, height=844))
    page.click('[data-tab="players"]')
    shot("roster-mobile")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert not errors, errors
    print("Full match checks passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, default=Path("bench/full-ui"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    job = json.loads((args.folder / "job.json").read_text())
    assert job["status"] == "ready"
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        target = Path(tmp) / "replays" / job["id"]
        target.mkdir(parents=True)
        for name in ("tracks.json", "preview.mp4"):
            try:
                os.link(args.folder / name, target / name)
            except OSError:
                shutil.copyfile(args.folder / name, target / name)
        (target / "job.json").write_text(
            json.dumps({**job, "edits": [], "revision": 0, "profiles": {}})
        )
        server = make_server(App(Path(tmp)), "127.0.0.1", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=1440, height=900))
        try:
            exercise(page, f"http://127.0.0.1:{server.server_port}", job, args.out)
        except Exception:
            page.screenshot(path=args.out / "error.png", full_page=True)
            raise
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
