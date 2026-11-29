"""Exercise a schematic drag, metric edit, and nearby readings on synthetic data."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
from threading import Thread

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[2]


def verify(browser, width, output):
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.goto(url)
    obj = page.locator("#object")
    obj.select_option("plant:fern")
    original = page.evaluate("fixture.snapshot()")
    handle = page.get_by_role("button", name="Переместить")
    box = handle.bounding_box()
    page.mouse.move(box["x"]+10, box["y"]+10)
    page.mouse.down()
    page.mouse.move(box["x"]+42, box["y"]+10)
    page.mouse.up()
    save = page.get_by_role("button", name="Сохранить сцену")
    expect(save).to_be_enabled()
    save.click()
    expect(save).to_be_disabled()
    moved = page.evaluate("fixture.snapshot()")
    assert original["objects"] == moved["objects"] and original["frames"] == moved["frames"]
    assert moved["schematic"]["plant:fern"]["x"] == original["schematic"]["plant:fern"]["x"]+1
    page.screenshot(path=output/f"schematic-{width}.png")
    page.locator("#mode").select_option("metric")
    page.locator('[name="X"]').fill("2.75")
    page.get_by_role("button", name="В черновик").click()
    save.click()
    expect(save).to_be_disabled()
    measured = page.evaluate("fixture.snapshot()")
    assert measured["schematic"] == moved["schematic"]
    fern = next(row for row in measured["objects"] if row["id"] == "plant:fern")
    assert fern["metric"]["position_m"][0] == 2.75
    page.get_by_text("Найти растения рядом с объектом").click()
    page.get_by_role("button", name="Найти", exact=True).click()
    expect(page.locator("#results")).to_contain_text("нет данных")
    expect(page.locator("#results")).to_contain_text("24 %")
    assert set(page.evaluate("fixture.commands")) == {"spatial_scene/get", "spatial_scene/replace", "spatial_scene/nearby"}
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=output/f"metric-{width}.png", full_page=True)
    page.close()


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1",0),partial(SimpleHTTPRequestHandler,directory=str(ROOT))) as server:
        url=f"http://127.0.0.1:{server.server_port}/tools/floorhouse-proof/"
        Thread(target=server.serve_forever,daemon=True).start()
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(executable_path=shutil.which("chromium") or shutil.which("google-chrome"))
            for width in (360,1024):
                verify(browser,width,args.out)
            browser.close()
        server.shutdown()
