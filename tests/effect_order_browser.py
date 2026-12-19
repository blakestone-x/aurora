"""Optional: python -m tests.effect_order_browser with cached Chromium."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora import server


def main():
    client = TestClient(server.app)
    requests, errors = [], []

    def forward(route):
        req = route.request
        path = urlsplit(req.url).path
        response = client.request(req.method, path)
        route.fulfill(status=response.status_code, body=response.content,
                      content_type=response.headers["content-type"])

    def respond(route):
        url = urlsplit(route.request.url)
        if url.hostname != "aurora.test":
            route.abort()
            return
        if url.path.startswith("/api/effect/"):
            requests.append(route)
            if len(requests) in (1, 3):
                return
        forward(route)

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.SETTINGS_PATH = Path(tmp) / "settings.json"
        server.PRESETS_PATH = Path(tmp) / "presets.json"
        assert client.post("/api/effect/wavefront").is_success
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        page = browser.new_page(reduced_motion="reduce", has_touch=True,
                                viewport={"width": 390, "height": 900})
        page.clock.install()
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda _ws: None)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=7000)
        effects = page.locator("#effects")
        plasma = effects.locator('[data-name="plasma"]')
        helix = effects.locator('[data-name="helix"]')
        fire = effects.locator('[data-name="fire"]')
        pressed = effects.get_by_role("button", pressed=True)
        pending = page.locator("#effect-status")

        with page.expect_request("**/api/effect/plasma"):
            plasma.tap()
        helix.tap()
        fire.tap()
        page.wait_for_timeout(300)
        if len(requests) > 1:
            already_running = server.engine.current()["effect"]
            forward(requests[0])
            raise AssertionError(
                f"Earlier Plasma overtook the latest pick: {already_running} -> "
                f"{server.engine.current()['effect']}"
            )
        expect(pending).to_contain_text("Fire")
        expect(pressed).to_have_attribute("data-name", "wavefront")
        forward(requests[0])
        expect(pressed).to_have_attribute("data-name", "fire")
        expect(pending).to_have_text("")
        assert [urlsplit(r.request.url).path for r in requests] == [
            "/api/effect/plasma", "/api/effect/fire"
        ]
        assert server.engine.current()["effect"] == "fire"

        # A held numeric shortcut should not enqueue copies. If transport
        # fails, do not send a waiting later pick while the result is unknown.
        with page.expect_request("**/api/effect/plasma"):
            page.keyboard.down("2")
        page.keyboard.down("2")
        page.keyboard.down("2")
        page.keyboard.up("2")
        helix.tap()
        expect(pending).to_contain_text("Helix")
        assert len(requests) == 3
        with page.expect_event("requestfailed", predicate=lambda req: req.url.endswith("/api/effect/plasma")):
            page.clock.fast_forward(5300)
        expect(page.locator("#toasts")).to_contain_text("Queued effect not sent")
        requests[-1].abort()
        expect(pending).to_have_text("")
        assert len(requests) == 3
        expect(pressed).to_have_attribute("data-name", "fire")
        helix.press("Enter")
        expect(pressed).to_have_attribute("data-name", "helix")
        expect(helix).to_be_focused()
        assert len(requests) == 4 and not errors
        browser.close()


if __name__ == "__main__":
    main()
