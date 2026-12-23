"""Exercise the shipped site, WebGL and WASM through a real browser."""
import json
import math
import tempfile
import threading
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


class Site(SimpleHTTPRequestHandler):
    def end_headers(self):
        # A normal HTTP cache must not mask a missing offline asset.
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def ready(page):
    page.wait_for_function("() => !!window.BreezeCAD")
    expect(page.locator("#document-name")).to_contain_text("Кронштейн")


def check_box(page, height, area, volume):
    props = page.evaluate("BreezeCAD.execute({command: 'part.properties'})")
    # Allow for OCCT bounds padding, far below the 0.001 mm input step.
    for value, expected in zip(props["size"], [40, 25, height], strict=True):
        assert math.isclose(value, expected, abs_tol=1e-5), props
    assert math.isclose(props["area"], area, rel_tol=1e-9), props
    assert math.isclose(props["volume"], volume, rel_tol=1e-9), props
    print("box", props["size"], props["area"], props["volume"], flush=True)


def extrude(page, distance, *, edit=False):
    page.locator("#tree button" if edit else "#extrude").click()
    page.locator("#extrude-form [name=distance]").fill(distance)
    page.locator("#extrude-form .primary").click()
    expect(page.locator("#extrude-dialog")).to_be_hidden()


def round_trip(page, path):
    page.locator("#new").click()
    expect(page.locator("#empty-tree")).to_be_visible()
    page.locator("#sketch").click()
    page.locator("[name=width]").fill("40")
    page.locator("[name=height]").fill("25")
    page.locator("#sketch-form .primary").click()
    extrude(page, "12 mm")
    check_box(page, 12, 3560, 12000)
    extrude(page, "18 mm", edit=True)
    check_box(page, 18, 4340, 18000)
    page.locator("#undo").click()
    check_box(page, 12, 3560, 12000)
    page.locator("#redo").click()
    check_box(page, 18, 4340, 18000)

    with page.expect_download() as download:
        page.locator("#save").click()
    assert download.value.suggested_filename.endswith(".bzc")
    download.value.save_as(path)
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        assert "manifest.json" in archive.namelist()
        sketch, solid = json.loads(archive.read("document.json"))["features"]
        assert (sketch["type"], solid["type"]) == ("sketch", "extrude")
        assert solid["distance"]["expression"] == "18 mm"

    page.locator("#new").click()
    expect(page.locator("#empty-tree")).to_be_visible()
    with page.expect_file_chooser() as picker:
        page.locator("#open").click()
    picker.value.set_files(path)
    expect(page.locator("#document-name")).to_have_text(path.stem)
    expect(page.locator("#tree li")).to_have_count(2)
    check_box(page, 18, 4340, 18000)
    extrude(page, "12 mm", edit=True)
    check_box(page, 12, 3560, 12000)
    page.locator("#undo").click()
    check_box(page, 18, 4340, 18000)
    print("PASS UI → .bzc → ZIP → open → edit → undo", path.name, flush=True)


def run(browser, work):
    with ThreadingHTTPServer(("127.0.0.1", 0), Site) as server:
        origin = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        context = browser.new_context()
        unexpected = []
        context.on("request", lambda r: unexpected.append((r.method, r.url))
                   if r.method != "GET" or not r.url.startswith(origin + "/") else None)
        page = context.new_page()
        page.goto(origin)
        page.evaluate("caches.open('other-app').then(() => true)")
        page.get_by_role("link", name="Попробовать в браузере").click()
        ready(page)
        round_trip(page, work / "Онлайн.bzc")
        assert not unexpected, unexpected
        page.evaluate("""async () => {
          if (await navigator.serviceWorker.getRegistration())
            await navigator.serviceWorker.ready;
        }""")
        page.close()
        server.shutdown()

    print("Server stopped. Opening /preview/ in a new offline tab", flush=True)
    context.set_offline(True)
    page = context.new_page()
    response = page.goto(origin + "/preview/")
    assert response.from_service_worker
    ready(page)
    round_trip(page, work / "Офлайн.bzc")
    assert not unexpected, unexpected
    assert page.evaluate("caches.has('other-app')")
    cached = page.evaluate("""async () => {
      const paths = [];
      for (const key of await caches.keys()) {
        const cache = await caches.open(key);
        for (const item of await cache.keys()) paths.push(item.url);
      }
      return paths;
    }""")
    models = [url for url in cached if url.endswith((".bzc", ".bza", ".bzp"))]
    assert models == [origin + "/preview/runtime/bracket.bzc"], cached
    print("PASS offline restart and static cache", cached, flush=True)
    context.close()


if __name__ == "__main__":
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as work:
        browser = pw.chromium.launch()
        print("Chromium", browser.version, flush=True)
        run(browser, Path(work))
        browser.close()
