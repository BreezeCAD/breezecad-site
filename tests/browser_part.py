"""Exercise the shipped site, WebGL and WASM through a real browser."""
import json
import math
import socket
import sys
import tempfile
import threading
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


ASSETS = {
    "/preview/", "/preview/commands.html", "/preview/preview.css", "/preview/preview.js",
    "/preview/viewport.js", "/preview/kernel-worker.js", "/preview/runtime/breezecad-web.mjs",
    "/preview/runtime/breezecad-web.wasm.gz", "/preview/runtime/bracket.bzc",
    "/assets/mark.svg", "/assets/fonts/IBMPlexSans-Regular.woff", "/favicon.svg",
}


def watch_editor(context, origin):
    allowed = {origin + path for path in ASSETS | {"/preview/offline.js", "/favicon.ico"}}
    unexpected = []

    def observe(request):
        if request.method != "GET" or request.url not in allowed:
            unexpected.append((request.method, request.url))

    context.on("request", observe)
    return unexpected


def cached_urls(page):
    return page.evaluate("""async () => {
      const paths = [];
      for (const key of await caches.keys()) {
        const cache = await caches.open(key);
        for (const item of await cache.keys()) paths.push(item.url);
      }
      return paths;
    }""")


class Site(SimpleHTTPRequestHandler):
    old_copy = False

    def do_GET(self):
        if self.path == "/preview/commands.html" and self.server.old_help:
            self.old_copy = True
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"previous release")
            return
        if self.path == "/preview/commands.html" and self.server.missing_help:
            self.send_error(404)
            return
        super().do_GET()

    def end_headers(self):
        # A normal HTTP cache must not mask a missing offline asset.
        self.send_header("Cache-Control", "max-age=3600" if self.old_copy else "no-store")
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
        server.missing_help = False
        server.old_help = True
        origin = f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        context = browser.new_context()
        page = context.new_page()
        page.goto(origin)
        page.evaluate("caches.open('other-app').then(() => true)")
        # A previous release may still be fresh in the ordinary HTTP cache.
        read_help = "fetch('/preview/commands.html').then(r => r.text())"
        assert page.evaluate(read_help) == "previous release"
        server.old_help = False
        unexpected = watch_editor(context, origin)
        page.get_by_role("link", name="Попробовать в браузере").click()
        ready(page)
        round_trip(page, work / "Онлайн.bzc")
        assert not unexpected, unexpected
        expect(page.locator("#status")).to_contain_text("Редактор доступен без сети", timeout=15000)
        print("Before shutdown", page.evaluate("""async () => {
          const reg = await navigator.serviceWorker.getRegistration();
          return [reg.scope, reg.active?.state, await caches.keys()];
        }"""), cached_urls(page), flush=True)
        page.close()
        server.shutdown()

    with socket.socket() as probe:
        assert probe.connect_ex(server.server_address) != 0, "site still reachable"
    print("Server stopped. Opening /preview/ in a new offline tab", flush=True)
    # The server is closed in every engine. Isolate WebKit's offline override
    # from the real connection refusal, without leaving any reachable origin.
    if browser.browser_type.name != "webkit":
        context.set_offline(True)
    page = context.new_page()
    page.on("requestfailed", lambda r: print("Failed", r.url, r.failure, flush=True))
    response = page.goto(origin + "/preview/")
    assert response.ok
    if browser.browser_type.name == "chromium":
        assert response.from_service_worker
    ready(page)
    expect(page.locator("#status")).to_contain_text("Редактор доступен без сети", timeout=15000)
    assert page.evaluate("!!navigator.serviceWorker.controller")
    round_trip(page, work / "Офлайн.bzc")
    assert not unexpected, unexpected
    assert page.evaluate("caches.has('other-app')")
    cached = cached_urls(page)
    assert sorted(cached) == sorted(origin + path for path in ASSETS), cached
    print("PASS offline restart and static cache", cached, flush=True)
    fresh = page.evaluate(read_help) == Path("preview/commands.html").read_text(encoding="utf-8")
    # Keep the registration, but evict one entry. Readiness must not be inferred
    # from an active worker alone on the next visit.
    assert page.evaluate("""async () => {
      for (const key of await caches.keys()) {
        if (await (await caches.open(key)).delete('./commands.html')) return true;
      }
      return false;
    }""")
    page.close()
    page = context.new_page()
    page.goto(origin + "/preview/")
    ready(page)
    page.wait_for_function("""() => /без сети|нужна сеть/.test(document.querySelector('#status').textContent)""")
    status = page.locator("#status").inner_text()
    print("Fresh help:", fresh, "After eviction:", status, flush=True)
    assert fresh, "stale help from a previous release"
    assert "нужна сеть" in status, "offline readiness despite eviction"
    assert not unexpected, unexpected
    print("PASS current help and detection of a missing asset", flush=True)
    context.close()


def failed_install(browser, work):
    with ThreadingHTTPServer(("127.0.0.1", 0), Site) as server:
        server.missing_help = True
        server.old_help = False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        context = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True)
        page = context.new_page()
        origin = f"http://127.0.0.1:{server.server_port}"
        unexpected = watch_editor(context, origin)
        page.goto(origin + "/preview/")
        ready(page)
        expect(page.locator("#status")).to_contain_text("нужна сеть", timeout=15000)
        page.locator("#tree-toggle").tap()
        expect(page.locator("#panel")).to_be_visible()
        round_trip(page, work / "Без кеша.bzc")
        assert not unexpected, unexpected
        assert not cached_urls(page)
        page.locator("#close").tap()
        page.wait_for_url(f"http://127.0.0.1:{server.server_port}/")
        context.close()
        server.shutdown()
        print("PASS failed install, narrow layout, touch tree and close", flush=True)


if __name__ == "__main__":
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as work:
        name = sys.argv[1] if len(sys.argv) > 1 else "chromium"
        browser = getattr(pw, name).launch(headless=False)
        print(name, browser.version, flush=True)
        run(browser, Path(work))
        failed_install(browser, Path(work))
        browser.close()
