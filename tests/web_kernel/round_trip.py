"""Real Desktop → browser → Desktop under GitHub Actions.

Use only the synthetic part created here. Serve only the static site copy.
PYTHONPATH includes tests and core/tools/bench{,/scenarios}.
"""
from contextlib import contextmanager
from copy import deepcopy
from difflib import unified_diff
from functools import partial
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile
import threading
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

from bench import Bench
from _common import new_part
from browser_part import ready, watch_editor


# A 40 × 24 plate carries a 10 × 6 boss centred on (2, 1).
# V = 960 h + 60 t. A = 1920 + 128 h + 32 t (the footprint cancels).
# (plate expression, plate height, boss height, volume, exposed area)
ORIGINAL = ("stepH * 2", 12, 3, 11700, 3552)
EDITED = ("stepH * 3", 18, 3, 17460, 4320)
REBUILT = ("stepH * 3", 24, 4, 23280, 5120)


def check_geometry(stage, expected, size, volume, area, edges):
    _, height, boss, want_volume, want_area = expected
    z = height + boss
    # OCCT can pad the box. This tolerance is below the 0.001 mm UI step.
    for actual, target in zip(size, [40, 24, z], strict=True):
        assert math.isclose(actual, target, abs_tol=1e-5), (stage, size)
    assert math.isclose(volume, want_volume, rel_tol=1e-9), (stage, volume)
    assert math.isclose(area, want_area, rel_tol=1e-9), (stage, area)
    top = [edge for edge in edges if all(abs(edge[p][2] - z) < 1e-5 for p in ("start", "end"))]
    assert len(top) == 4, (stage, top)
    for x, y in [(-3, -2), (-3, 4), (7, -2), (7, 4)]:
        assert sum(math.dist(edge[p], (x, y, z)) < 1e-5
                   for edge in top for p in ("start", "end")) == 2, (stage, x, y, top)
    print("PASS geometry", stage, size, volume, area)


def archive(path, *, web=False):
    with ZipFile(path) as z:
        assert z.testzip() is None
        manifest = json.loads(z.read("manifest.json"))
        assert (manifest["format"], manifest["documentType"], manifest["formatVersion"]) == ("bzc", "part", 1)
        assert manifest["internalUnits"] == {"length": "mm", "angle": "rad"}
        if web:
            assert manifest["generator"] == "BreezeCAD Web", manifest
        print("ZIP", path.name, manifest["generator"], manifest.get("kernel"))
        return json.loads(z.read("document.json"))


def check_model(doc, source, expected):
    expression, height, boss, _, _ = expected
    features = doc["features"]
    profile, plate, sketch, pad = features
    assert [f["type"] for f in features] == ["sketch", "extrude", "sketch", "extrude"]
    assert plate["sketch"] == profile["id"] and pad["sketch"] == sketch["id"]
    assert pad["operation"] == "join"
    placement = sketch["placement"]
    assert placement["onFace"] and placement["support"] == plate["id"]
    assert math.dist(placement["face"]["normal"], (0, 0, 1)) < 1e-8
    assert abs(placement["face"]["point"][2] - height) < 1e-6
    assert math.dist(placement["frame"]["origin"], (0, 0, height)) < 1e-6
    assert doc["units"]["length"] == "mm"
    variable, = doc["variables"]
    assert (variable["name"], variable["expression"], variable["value"]) == ("stepH", "6 mm", 6)
    for index, formula, value in [(1, expression, height), (3, "stepH / 2", boss)]:
        distance = features[index]["distance"]
        assert distance["name"] and distance["quantity"] == "length"
        assert distance["expression"] == formula and distance["value"] == value, distance
    for i in (0, 2):
        assert sum("parameter" in c for c in features[i]["constraints"]) == 2

    # Compare all fields and IDs. Only the expression, its cached value and
    # the two derived elevations can change. The manifest has its own timestamp.
    want = deepcopy(source)
    if expected == EDITED:
        want["features"][1]["distance"].update(expression=expression, value=height)
        support = want["features"][2]["placement"]
        support["face"]["point"][2] = height
        support["frame"]["origin"][2] = height
    if doc != want:
        def lines(value):
            return json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False).splitlines()
        raise AssertionError("\n".join(unified_diff(lines(want), lines(doc), "expected", "document.json")))


def negative_controls(source):
    # Even the frozen value has the right initial solid.
    for field in ("expression", "sketch", "support"):
        broken = deepcopy(source)
        profile, plate, sketch, pad = broken["features"]
        if field == "expression":
            plate["distance"]["expression"] = "12 mm"
        elif field == "sketch":
            pad["sketch"] = profile["id"]
        else:
            sketch["placement"]["support"] = 0
        try:
            check_model(broken, source, ORIGINAL)
        except AssertionError:
            print("REJECT", field)
        else:
            raise AssertionError(f"missed mutation in {field}")


def desktop_geometry(app, stage, expected):
    app.settle()
    tree = app.run("part.tree")["features"]
    assert len(tree) == 4 and all(f["state"] == "ok" for f in tree), tree
    for i in (1, 2, 3):
        assert tree[i - 1]["id"] in tree[i]["uses"], tree[i]
    p = app.run("part.properties")
    assert p["bodies"] == 1
    check_geometry(stage, expected, p["size_mm"], p["volume_mm3"], p["area_mm2"],
                   app.run("part.edges", limit=0)["edges"])
    assert not app.problems(), app.problems()
    assert not app.errors_on_screen(), app.errors_on_screen()


def create_desktop(path):
    with Bench(work=str(path.parent / "create")) as app:
        new_part(app)
        app.run("part.set_variable", name="stepH", value="6 mm")
        first = app.run("sketch.create", plane="XY")["id"]
        app.run("sketch.add", sketch=first, items=[
            {"type": "rectangle", "corner": [-20, -12], "opposite": [20, 12]}])
        app.run("feature.extrude", sketch=first, distance=ORIGINAL[0], taper="0 deg")
        top, = app.run("part.faces", normal=[0, 0, 1])["faces"]
        second = app.run("sketch.create", face=top["face"])["id"]
        app.run("sketch.add", sketch=second, items=[
            {"type": "rectangle", "corner": [-3, -2], "opposite": [7, 4]}])
        app.run("feature.extrude", sketch=second, distance="stepH / 2", operation="join")
        desktop_geometry(app, "Desktop source", ORIGINAL)
        app.run("doc.save", path=str(path))
        assert not app.problems(), app.problems()


def reopen_desktop(path, source, expected):
    # Open a file through a fresh application process with its own settings.
    with Bench(file=str(path), work=str(path.with_suffix(".bench"))) as app:
        desktop_geometry(app, "Desktop " + path.name, expected)
        params = {p["name"]: p for p in app.run("part.parameters")}
        for idx, formula in ((1, expected[0]), (3, "stepH / 2")):
            feature = source["features"][idx]
            param = params[feature["distance"]["name"]]
            assert (param["owner_id"], param["expression"]) == (feature["id"], formula)
        assert params["stepH"]["expression"] == "6 mm"
        if expected == EDITED:
            app.run("part.set_parameter", name="stepH", value="8 mm")
            desktop_geometry(app, "Desktop variable update", REBUILT)
            app.run("doc.undo")
            desktop_geometry(app, "Desktop undo", EDITED)


@contextmanager
def serve(root):
    handler = partial(SimpleHTTPRequestHandler, directory=str(root))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()


def browser_geometry(page, stage, expected):
    tree = page.evaluate("BreezeCAD.execute({command: 'part.tree'})")
    assert not tree["warnings"] and len(tree["nodes"]) == 4, tree
    # The pinned C++ interface sends doc::FeatureState::Ok as 1.
    assert all(node["state"] == 1 and not node["message"] for node in tree["nodes"]), tree
    assert tree["nodes"][1]["distance"] == expected[0], tree
    assert tree["nodes"][3]["distance"] == "stepH / 2", tree
    p = page.evaluate("BreezeCAD.execute({command: 'part.properties'})")
    edges = page.evaluate("BreezeCAD.execute({command: 'part.edges'})")
    check_geometry(stage, expected, p["size"], p["volume"], p["area"], edges)


def download(page, path):
    with page.expect_download() as item:
        page.locator("#save").click()
    assert item.value.suggested_filename.endswith(".bzc")
    item.value.save_as(path)


def transfer(work, root, original, source, label):
    same = work / (label + "-unchanged.bzc")
    undone = work / (label + "-undo.bzc")
    edited = work / (label + "-edited.bzc")
    with serve(root) as origin, sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context()
        page = context.new_page()
        page.goto(origin)
        link = page.get_by_role("link", name="Попробовать в браузере")
        link.scroll_into_view_if_needed()
        # The landing page starts lazy image requests after the load event.
        # Drain these before observing the entire navigation into the editor.
        page.wait_for_load_state("networkidle")
        unexpected = watch_editor(context, origin)
        link.click()
        ready(page)
        with page.expect_file_chooser() as picker:
            page.locator("#open").click()
        picker.value.set_files(original)
        expect(page.locator("#document-name")).to_have_text(original.stem)
        browser_geometry(page, label + " open", ORIGINAL)
        download(page, same)
        check_model(archive(same, web=True), source, ORIGINAL)
        page.locator("#tree button").first.click()
        field = page.locator("#extrude-form [name=distance]")
        expect(field).to_have_value(ORIGINAL[0])
        field.fill(EDITED[0])
        page.locator("#extrude-form .primary").click()
        expect(page.locator("#extrude-dialog")).to_be_hidden()
        browser_geometry(page, label + " edit", EDITED)
        page.locator("#undo").click()
        browser_geometry(page, label + " undo", ORIGINAL)
        download(page, undone)
        check_model(archive(undone, web=True), source, ORIGINAL)
        page.locator("#redo").click()
        browser_geometry(page, label + " redo", EDITED)
        download(page, edited)
        check_model(archive(edited, web=True), source, EDITED)
        browser.close()
        assert not unexpected, unexpected
    reopen_desktop(same, source, ORIGINAL)
    reopen_desktop(edited, source, EDITED)


def run(work, runtime):
    root = work / "site"
    for directory in ("preview", "assets", "data"):
        shutil.copytree(directory, root / directory)
    for name in ("index.html", "favicon.svg"):
        shutil.copy(name, root)
    original = work / "Ступень.bzc"
    create_desktop(original)
    digest = sha256(original.read_bytes()).hexdigest()
    source = archive(original)
    check_model(source, source, ORIGINAL)
    negative_controls(source)
    for label in ("next", "shipped"):
        folder = runtime if label == "next" else Path("preview/runtime")
        for name in ("breezecad-web.mjs", "breezecad-web.wasm.gz", "bracket.bzc"):
            target = root / "preview/runtime" / name
            shutil.copyfile(folder / name, target)
            print(label, name, sha256(target.read_bytes()).hexdigest())
        transfer(work, root, original, source, label)
        assert sha256(original.read_bytes()).hexdigest() == digest
        print("PASS Desktop →", label, "→ Desktop, unchanged original", digest)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        run(Path(work), Path(sys.argv[1]))
