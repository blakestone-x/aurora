"""Optional: python -m tests.master_recovery_browser with cached Chromium."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora import server


def main():
    client = TestClient(server.app)
    writes, reads, errors, held_writes = [], [], [], []
    failure = "refuse"
    hold = hold_write = False

    def fulfill(route):
        req = route.request
        path = urlsplit(req.url).path
        result = client.request(req.method, path, json=req.post_data_json if req.post_data else None)
        route.fulfill(status=result.status_code, body=result.content,
                      content_type=result.headers["content-type"])

    def respond(route):
        url = urlsplit(route.request.url)
        if url.hostname != "aurora.test":
            route.abort()
            return
        if route.request.method == "POST":
            writes.append((url.path, route.request.post_data_json))
        if url.path == "/api/master":
            if failure == "refuse":
                route.fulfill(status=503, json={"error": "synthetic refusal"})
                return
            if failure == "abort":
                route.abort()
                return
            if hold_write:
                held_writes.append(route)
                return
        if url.path == "/api/state":
            reads.append(route)
            if hold:
                return
        fulfill(route)

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.SETTINGS_PATH = Path(tmp) / "settings.json"
        server.PRESETS_PATH = Path(tmp) / "presets.json"
        assert client.post("/api/master", json={"brightness": 1, "gamma": 1}).is_success
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        page = browser.new_page(reduced_motion="reduce")
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda _ws: None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=6000)
        brightness = page.get_by_role("slider", name="Master brightness")
        brightness.press("Home")
        expect(page.locator("#toasts")).to_contain_text("master update failed")
        assert server.engine.master["brightness"] == 1
        expect(brightness).to_have_attribute("aria-valuetext", "0 %")

        reset = page.get_by_role("button", name="Use current master settings")
        expect(reset).to_be_visible(timeout=2000)
        expect(page.locator("#master-status")).to_contain_text("not confirmed")
        assert writes == [("/api/master", {"brightness": 0})]

        # Using server state should be read-only and keep a later Save from
        # silently replaying the earlier optimistic brightness.
        original = server.SETTINGS_PATH.read_bytes()
        hold = True
        with page.expect_request("**/api/state"):
            reset.press("Enter")
        expect(reset).to_have_attribute("aria-disabled", "true")
        reads[-1].fulfill(status=503, json={"error": "readback unavailable"})
        expect(page.locator("#master-status")).to_contain_text("unconfirmed edit is still available")
        expect(brightness).to_have_value("0")
        expect(reset).to_be_focused()
        assert len(writes) == 1

        hold = False
        reset.press("Enter")
        expect(brightness).to_have_value("1")
        expect(brightness).to_have_attribute("aria-valuetext", "100 %")
        expect(brightness).to_be_focused()
        expect(reset).to_be_hidden()
        assert len(reads) == 3 and len(writes) == 1
        assert server.SETTINGS_PATH.read_bytes() == original
        failure = None
        page.get_by_role("textbox", name="Preset name").fill("Confirmed master")
        page.locator("#preset-save-btn").press("Enter")
        expect(page.get_by_role("button", name="Apply preset Confirmed master")).to_be_visible()
        assert writes == [
            ("/api/master", {"brightness": 0}), ("/api/presets", {"name": "Confirmed master", "createOnly": True}),
        ], writes
        assert client.get("/api/presets").json()["presets"][0]["master"]["brightness"] == 1

        # On an unknown transport outcome, retain a genuinely newer draft
        # even when the operator checks the latest confirmed server values.
        failure = "abort"
        brightness.press("Home")
        expect(reset).to_be_visible()
        expect(page.locator("#master-status")).to_contain_text("not confirmed")
        hold = hold_write = True
        with page.expect_request("**/api/state"):
            reset.press("Enter")
        failure = None
        brightness.press("ArrowRight")
        expect(brightness).to_have_attribute("aria-valuetext", "1 %")
        assert len(writes) == 3, writes
        hold = False
        with page.expect_request("**/api/master"):
            fulfill(reads[-1])
        end = monotonic() + 2
        while not held_writes and monotonic() < end:
            page.wait_for_timeout(40)
        assert len(held_writes) == 1, writes
        expect(brightness).to_have_attribute("aria-valuetext", "1 %")
        expect(brightness).to_be_focused()
        expect(reset).to_be_hidden()
        assert writes[-1] == ("/api/master", {"brightness": 0.01})
        assert server.engine.master["brightness"] == 1
        with page.expect_response("**/api/master"):
            fulfill(held_writes[0])
        assert server.engine.master["brightness"] == 0.01
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
