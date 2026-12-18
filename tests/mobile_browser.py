"""Optional Chromium smoke test for the phone console and desktop layout."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import TimeoutError, expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora import server


def main():
    calls, errors, patches, held = [], [], [], []
    hold_rotation = False
    client = TestClient(server.app)

    def persist_route(route, path):
        result = client.request(route.request.method, path,
                                json=route.request.post_data_json if path == "/api/layout/unit" else None)
        route.fulfill(status=result.status_code, body=result.content,
                      content_type=result.headers["content-type"])

    def respond(route):
        path = urlsplit(route.request.url).path
        method = route.request.method
        if method == "POST":
            calls.append(path)
        if path == "/api/layout/unit":
            patches.append(route.request.post_data_json)
            if hold_rotation:
                held.append(route)
                return
        if path.startswith(("/static/", "/api/effect/", "/api/identify/")) or path in (
            "/", "/api/state", "/api/presets", "/api/layout/unit"
        ):
            persist_route(route, path)
        else:
            route.abort()

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.SETTINGS_PATH = Path(tmp) / "settings.json"
        server.PRESETS_PATH = Path(tmp) / "presets.json"
        server.LAYOUT_PATH = Path(tmp) / "layout.json"
        assert client.post("/api/layout/unit", json={"uid": "fan-0", "rotation_deg": 357.5}).is_success
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        phone = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True,
                                 has_touch=True, reduced_motion="no-preference")
        phone.route("**/*", respond)
        phone.route_web_socket("**/ws", lambda ws: None)
        phone.on("pageerror", lambda e: errors.append(str(e)))
        phone.goto("http://aurora.test/")
        phone.wait_for_function("!!window.__aurora", timeout=5000)
        boxes = phone.evaluate("""() => Object.fromEntries(
            ['tree', 'viewport', 'inspector', 'scene'].map(id => {
                const rect = document.getElementById(id).getBoundingClientRect();
                return [id, {x: rect.x, y: rect.y, width: rect.width, right: rect.right, height: rect.height}];
            }))""")
        assert boxes["scene"]["width"] >= 350 and boxes["scene"]["height"] >= 200, boxes
        assert all(0 <= b["x"] < b["right"] <= 390 for b in boxes.values()), boxes
        assert boxes["tree"]["y"] < boxes["viewport"]["y"] < boxes["inspector"]["y"], boxes
        assert phone.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert phone.evaluate("document.documentElement.scrollHeight > innerHeight")

        plasma = phone.get_by_role("button", name="Plasma")
        plasma.tap()
        expect(phone.get_by_role("button", name="Plasma", pressed=True)).to_be_visible()
        assert calls == ["/api/effect/plasma"], calls

        enter = phone.get_by_role("button", name="Enter Show Mode")
        exit_show = phone.get_by_role("button", name="Exit Show Mode")
        expect(enter).to_be_visible(timeout=1500)
        expect(exit_show).to_be_hidden()
        enter.tap()
        expect(phone.locator("#shell")).to_have_class("show-fade show-mode")
        expect(phone.locator("#inspector")).to_be_hidden()
        viewport = phone.locator("#viewport").bounding_box()
        assert viewport["width"] == 390 and viewport["height"] > 800, viewport
        expect(exit_show).to_be_focused()
        exit_show.tap()
        expect(plasma).to_be_visible()
        expect(enter).to_be_focused()
        expect(exit_show).to_be_hidden()

        # Touch can also escape a page opened directly in wallboard mode.
        phone.goto("http://aurora.test/?show=1")
        phone.wait_for_function("!!window.__aurora", timeout=5000)
        expect(phone.locator("#shell")).to_have_class("show-fade show-mode")
        exit_show.tap()
        expect(enter).to_be_focused()
        expect(plasma).to_be_visible()
        assert calls == ["/api/effect/plasma"], calls

        # Pan one real model's callout anchor to the edge of the phone preview.
        phone.locator('#tree button[aria-label^="fan-0 in "]').tap()
        readout = phone.locator("#readout")

        def pan_callout(x, y):
            phone.evaluate("""([x, y]) => {
                const { vp, getEntry } = window.__aurora;
                const fan = getEntry('fan-0');
                const anchor = fan.center.clone().addScaledVector(fan.normal, 40);
                const target = anchor.clone().project(vp.camera);
                target.x = x;
                target.y = y;
                const shift = anchor.sub(target.unproject(vp.camera));
                vp.camera.position.add(shift);
                vp.controls.target.add(shift);
                vp.controls.update();
                vp.camera.updateMatrixWorld();
            }""", [x, y])

        def expect_callout_inside():
            try:
                phone.wait_for_function("""() => {
                    const canvas = document.querySelector('#scene').getBoundingClientRect();
                    const el = document.querySelector('#readout');
                    const card = el.getBoundingClientRect();
                    return !el.hidden && getComputedStyle(el).visibility === 'visible'
                        && card.left >= canvas.left && card.right <= canvas.right
                        && card.top >= canvas.top && card.bottom <= canvas.bottom;
                }""", timeout=2500)
            except TimeoutError as exc:
                bounds = phone.evaluate("""() => Object.fromEntries(['scene', 'readout'].map(id =>
                    [id, document.getElementById(id).getBoundingClientRect().toJSON()]))""")
                raise AssertionError(f"Selected-unit callout escaped the viewport: {bounds}") from exc

        pan_callout(0.85, 0.92)
        expect_callout_inside()
        expect(readout).to_contain_text("fan-0")
        pan_callout(-0.85, -0.92)
        expect_callout_inside()
        pan_callout(0, 1.3)
        expect(readout).to_be_hidden()
        assert calls == ["/api/effect/plasma", "/api/identify/fan-0"], calls

        increase = phone.get_by_role("button", name="Increase ring rotation by 5 degrees")
        decrease = phone.get_by_role("button", name="Decrease ring rotation by 5 degrees")
        rotation = phone.get_by_role("spinbutton", name="Ring rotation, degrees")
        expect(increase).to_be_visible(timeout=1500)
        expect(rotation).to_have_value("357.5")
        increase.tap()
        expect(rotation).to_have_value("2.5")
        assert patches == [{"uid": "fan-0", "rotation_deg": 2.5}], patches

        decrease.focus()
        phone.keyboard.down("Enter")
        phone.keyboard.down("Enter")  # One held activation, not two button taps.
        phone.keyboard.up("Enter")
        expect(rotation).to_have_value("357.5")
        expect(decrease).to_be_focused()
        assert patches[-1] == {"uid": "fan-0", "rotation_deg": 357.5}, patches
        assert len(patches) == 2, patches

        phone.keyboard.press("ArrowRight")
        expect(rotation).to_have_value("2.5")
        expect(decrease).to_be_focused()
        assert patches[-1] == {"uid": "fan-0", "rotation_deg": 2.5}, patches
        assert len(patches) == 3, patches
        # Leaving a typed angle for a nudge must use the typed draft and
        # send the combined result, not a stale offset or a duplicate save.
        rotation.fill("22.5")
        increase.tap()
        expect(rotation).to_have_value("27.5")
        assert patches[-1] == {"uid": "fan-0", "rotation_deg": 27.5}, patches
        assert len(patches) == 4, patches
        layout = server.Layout.load(server.LAYOUT_PATH)
        assert next(u.rotation_deg for u in layout.units if u.uid == "fan-0") == 27.5

        hold_rotation = True
        with phone.expect_request("**/api/layout/unit"):
            increase.tap()
        increase.tap()
        phone.wait_for_timeout(350)  # Let the newer draft’s debounce mature.
        assert len(held) == 1 and len(patches) == 5, patches
        assert patches[-1]["rotation_deg"] == 32.5
        hold_rotation = False
        with phone.expect_response(lambda response: response.url.endswith("/api/layout/unit") and
                                   response.request.post_data_json["rotation_deg"] == 37.5):
            persist_route(held[0], "/api/layout/unit")
        expect(rotation).to_have_value("37.5")
        assert len(patches) == 6, patches
        layout = server.Layout.load(server.LAYOUT_PATH)
        assert next(u.rotation_deg for u in layout.units if u.uid == "fan-0") == 37.5

        desktop = browser.new_page(viewport={"width": 1280, "height": 800}, reduced_motion="reduce")
        desktop.route("**/*", respond)
        desktop.route_web_socket("**/ws", lambda ws: None)
        desktop.on("pageerror", lambda e: errors.append(str(e)))
        desktop.goto("http://aurora.test/")
        desktop.wait_for_function("!!window.__aurora", timeout=5000)
        assert desktop.locator("#tree").bounding_box()["width"] == 240
        assert desktop.locator("#viewport").bounding_box()["x"] == 240
        assert desktop.locator("#inspector").bounding_box()["width"] == 300
        expect(desktop.get_by_role("button", name="Enter Show Mode")).to_be_hidden()
        desktop.keyboard.press("f")
        expect(desktop.locator("#shell")).to_have_class("show-fade show-mode")
        expect(desktop.get_by_role("button", name="Exit Show Mode")).to_be_hidden()
        desktop.keyboard.press("Escape")
        expect(desktop.locator("#inspector")).to_be_visible()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
