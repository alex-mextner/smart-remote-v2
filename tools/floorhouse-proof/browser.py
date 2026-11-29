"""Exercise a schematic drag, metric edit, and nearby readings on synthetic data."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import sys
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
    timestamp = page.locator('[name="timestamp"]')
    acquired_at = timestamp.input_value()
    page.locator('[name="X"]').fill("2.75")
    expect(timestamp).to_have_value("")
    timestamp.fill(acquired_at)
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
    page.evaluate("fixture.defer()")
    page.locator("#radius").fill("1")
    page.locator("#near").click()
    page.locator("#radius").fill("2")
    page.locator("#near").click()
    page.wait_for_function("fixture.pending.length === 2")
    page.evaluate("fixture.resolve(1, 'Актуальный')")
    expect(page.locator("#results")).to_contain_text("Актуальный")
    page.evaluate("fixture.resolve(0, 'Старый')")
    expect(page.locator("#results")).not_to_contain_text("Старый")
    obj.select_option("plant:palm")
    expect(page.locator("#results")).to_be_empty()
    page.close()


def verify_context(browser):
    page = browser.new_page()
    page.goto(url)
    expect(page.locator("#status")).to_contain_text("Ревизия")
    page.evaluate("fixture.configure({cardId: ''})")
    expect(page.locator("#status")).to_contain_text("идентификаторы")
    page.evaluate("fixture.configure({})")
    expect(page.locator("#status")).to_contain_text("Ревизия")
    page.close()


def verify_tab_drafts(browser):
    context = browser.new_context()
    first = context.new_page()
    second = context.new_page()
    first.goto(url)
    expect(first.locator("#status")).to_contain_text("Ревизия")
    first.locator("#object").select_option("plant:fern")
    first.locator('[name="x"]').fill("66")
    first.get_by_role("button", name="В черновик").click()
    second.goto(url)
    expect(second.locator("#status")).to_contain_text("Ревизия")
    expect(second.locator("#status")).not_to_contain_text("Есть правки")
    second.locator("#object").select_option("plant:fern")
    second.locator('[name="x"]').fill("77")
    second.get_by_role("button", name="В черновик").click()
    second.locator("#discard").click()

    first.reload()
    expect(first.locator("#status")).to_contain_text("Есть правки")
    first.locator("#object").select_option("plant:palm")
    first.locator("#object").select_option("plant:fern")
    expect(first.locator('[name="x"]')).to_have_value("66")

    second.evaluate("""() => {
        const editor = document.querySelector('floorhouse-scene-editor');
        localStorage.setItem(editor.session.key, JSON.stringify({
            base: editor.session.base,
            ops: [{mode: 'schematic', id: 'plant:fern', layout: {x: 88}}]
        }));
    }""")
    second.reload()
    expect(second.locator("#status")).not_to_contain_text("Есть правки")
    second.get_by_role("button", name="Восстановить старый черновик").click()
    expect(second.locator("#status")).to_contain_text("Есть правки")
    second.locator("#object").select_option("plant:palm")
    second.locator("#object").select_option("plant:fern")
    expect(second.locator('[name="x"]')).to_have_value("88")
    assert second.evaluate("localStorage.getItem(document.querySelector('floorhouse-scene-editor').session.key).includes('88')")

    second.evaluate("""() => {
        const {key} = document.querySelector('floorhouse-scene-editor').session;
        sessionStorage.setItem(key, 'obsolete {draft');
    }""")
    second.reload()
    expect(second.locator("#status")).to_contain_text("Показана опубликованная сцена")
    assert second.evaluate("""() => {
        const {key} = document.querySelector('floorhouse-scene-editor').session;
        return sessionStorage.getItem(key + ':rejected') === 'obsolete {draft';
    }""")
    second.locator("#object").select_option("plant:fern")
    second.locator('[name="x"]').fill("99")
    second.get_by_role("button", name="В черновик").click()
    expect(second.locator("#status")).to_contain_text("Есть правки")
    context.close()


def main(log):
    global url
    parser=argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1",0),partial(SimpleHTTPRequestHandler,directory=str(ROOT))) as server:
        url=f"http://127.0.0.1:{server.server_port}/tools/floorhouse-proof/"
        Thread(target=server.serve_forever,daemon=True).start()
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(executable_path=shutil.which("chromium") or shutil.which("google-chrome"))
            log(f"Chromium version {browser.version}")
            verify_context(browser)
            verify_tab_drafts(browser)
            for width in (360,1024):
                log(f"checking synthetic browser at {width}px")
                verify(browser,width,args.out)
            browser.close()
        server.shutdown()


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT/"tools"))
    from floorhouse_log import progress
    with progress("floorhouse-browser") as log:
        main(log)
