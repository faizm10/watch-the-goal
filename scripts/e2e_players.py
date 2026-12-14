"""Player journey using two Metrica windows and optionally a private local clip."""

import argparse
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from watch_the_goal.app import App
from watch_the_goal.server import make_server


def check(page, base, args):
    page.set_default_timeout(15000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def shot(label):
        page.screenshot(path=args.out / (label + ".png"), full_page=True)

    def data():
        return page.request.get(
            base + "/api/replay/result?id=" + page.url.split("#")[1]
        ).json()

    def seek(i):
        page.eval_on_selector(
            "#seek", "(e,i)=>{e.value=i;e.dispatchEvent(new Event('input'))}", i
        )

    def click_point(selector, x, y):
        box = page.locator(selector).bounding_box()
        if selector == "#pitch":
            scale = min(box["width"] / 114, box["height"] / 77)
            x = box["width"] / 2 + (x - 52.5) * scale
            y = box["height"] / 2 + (y - 34) * scale
        else:
            x *= box["width"]
            y *= box["height"]
        page.locator(selector).click(position={"x": x, "y": y})

    page.goto(base + "/replay")
    page.click("#demo")
    expect(page.locator("#work")).to_be_visible(timeout=120000)
    assert page.locator("[data-tab]").all_text_contents() == [
        "Overview",
        "Players",
        "Tactics",
        "Events",
    ]
    d = data()
    h = d["frames"][0]["points"]["H2"]
    click_point("#pitch", h["x"], h["y"])
    expect(page.locator("#playerName")).to_have_text("Player H2")
    expect(page.locator("#personalExport")).to_be_enabled()
    page.click("#identity")
    page.fill("#fullName", "Test Player")
    page.fill("#number", "42")
    page.select_option("#position", "Full-back")
    page.click("#saveProfile")
    expect(page.locator("#playerName")).to_have_text("Test Player")
    key = data()["roster"]["H2"]["profile"]
    page.click("#rosterBack")
    page.fill("#search", "test player")
    expect(page.locator(".person")).to_have_count(1)
    page.click(".person")
    expect(page.locator("#personalExport")).to_be_enabled()
    page.click("#follow")
    page.click("#heat")
    seek(387)
    page.click("#bookmark")
    expect(page.locator("#bookmark")).to_have_text("★ Saved")
    expect(page.locator("#highlights")).to_be_enabled()
    page.click("#highlights")
    page.wait_for_function("Number(document.querySelector('#seek').value)>315")
    # H2 has no qualifying sprint. This sequence ends two seconds after the save.
    expect(page.locator("#seek")).to_have_value("437", timeout=10000)
    expect(page.locator("#play")).to_have_text("▶")
    page.click("#endWindow")
    expect(page.locator("#movement")).to_contain_text("1:30.00")
    shot("follow")
    page.click("#advanced summary")
    expect(page.locator("#figures")).to_contain_text("Average speed")
    shot("details")
    page.click("#advanced summary")
    page.click("#coaching summary")
    if args.ollama:
        page.check("#coachModel")
    page.fill("#coachQuestion", "Show me moments when I lost possession")
    page.click("#coachAsk")
    expect(page.locator("#feedback button").first).to_be_visible(timeout=60000)
    print("Coach", page.inner_text("#feedback"))
    if args.ollama:
        assert "Ollama" in page.inner_text("#feedback")
    page.locator("#feedback button").first.click()
    assert page.input_value("#seek") == "387"
    shot("coach")
    with page.expect_download() as export:
        page.click("#personalExport")
    out = args.out / "individual.html"
    export.value.save_as(out)
    assert "Test Player" in out.read_text()
    # A manually reviewed outcome belongs to the selected track and sample only.
    page.click("#fix")
    page.select_option("#kind", "incomplete pass")
    page.click("#mark")
    expect(page.locator("#revision")).to_contain_text("3 corrections")
    page.click("#openReview")
    page.click("#advanced summary")
    expect(page.locator("#figures")).to_contain_text("0 / 1")
    seek(386)
    expect(page.locator("#figures")).not_to_contain_text("0 / 1")
    page.click("#add")
    page.select_option("#type", "sample")
    page.fill("#start", "120")
    page.fill("#seconds", "15")
    page.click("#submit")
    page.wait_for_function("id=>location.hash!=='#'+id", arg=d["id"])
    page.select_option("#track", "H2")
    page.click("#identity")
    page.select_option("#existing", key)
    page.select_option("#position", "Winger")
    page.click("#saveProfile")
    expect(page.locator("#playerName")).to_have_text("Test Player")
    page.click("#history")
    expect(page.locator("#historyList section")).to_have_count(2)
    shot("history")
    page.select_option("#roleFilter", "Full-back")
    expect(page.locator("#trendList .trendLine")).to_have_count(1)
    page.set_viewport_size(dict(width=390, height=844))
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.get_by_text("★ 0:15.48").click()
    expect(page.locator("#follow")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#personalExport")).to_be_enabled()
    assert page.input_value("#seek") == "387"
    shot("mobile-player")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    if args.video:
        page.set_viewport_size(dict(width=1440, height=900))
        page.click("#add")
        page.select_option("#type", "video")
        page.set_input_files("#file", args.video)
        page.fill("#seconds", "7")
        page.click("#submit")
        expect(page.locator("#camera")).to_be_visible(timeout=120000)
        page.wait_for_function("document.querySelector('video').readyState>=2")
        camera = data()
        f = camera["frames"][0]
        pid, p = next(
            (k, p) for k, p in f["points"].items() if k != "ball" and p["v"] < 0.95
        )
        click_point("#overlay", p["u"], p["v"])
        expect(page.locator("#playerName")).to_have_text("Player " + pid)
        page.click("#follow")
        expect(page.locator("#personalExport")).to_be_enabled()
        shot("camera-player")
        page.click("#fix")
        page.click("#previewFragment")
        other = page.input_value("#fragment")
        expect(page.locator("#joinNote")).to_contain_text("Previewing " + other)
        page.click("#join")
        expect(page.locator("#undo")).to_be_enabled()
        joined = data()
        assert other not in joined["roster"] and pid in joined["roster"]
        page.click("#undo")
        expect(page.locator("#undo")).to_be_disabled()
        assert other in data()["roster"]
    assert not errors, errors
    print("Player workflow passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path)
    parser.add_argument("--ollama", action="store_true")
    parser.add_argument("--out", type=Path, default=Path("bench/player-ui"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        server = make_server(App(Path(tmp)), "127.0.0.1", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        try:
            check(page, f"http://127.0.0.1:{server.server_port}", args)
        except Exception:
            page.screenshot(path=args.out / "error.png", full_page=True)
            raise
        finally:
            browser.close()
            server.shutdown()
            server.server_close()
