"""Optional Chromium smoke test for the phone console and desktop layout."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora import server


def main():
    calls, errors = [], []
    client = TestClient(server.app)

    def respond(route):
        path = urlsplit(route.request.url).path
        method = route.request.method
        if method == "POST":
            calls.append(path)
        if path.startswith(("/static/", "/api/effect/")) or path in ("/", "/api/state", "/api/presets"):
            result = client.request(method, path)
            route.fulfill(status=result.status_code, body=result.content,
                          content_type=result.headers["content-type"])
        else:
            route.abort()

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.SETTINGS_PATH = Path(tmp) / "settings.json"
        server.PRESETS_PATH = Path(tmp) / "presets.json"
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
