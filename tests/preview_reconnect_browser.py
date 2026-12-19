"""Optional: python -m tests.preview_reconnect_browser with cached Chromium."""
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
    sockets, reads, writes, errors = [], [], [], []
    hold_read = False

    def route_request(route):
        req = route.request
        url = urlsplit(req.url)
        if url.hostname != "aurora.test":
            route.abort()
            return
        if req.method == "POST":
            writes.append(url.path)
        if url.path == "/api/state":
            reads.append(route)
            if hold_read:
                return
        result = client.request(req.method, url.path, json=req.post_data_json if req.post_data else None)
        route.fulfill(status=result.status_code, body=result.content,
                      content_type=result.headers["content-type"])

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.LAYOUT_PATH = Path(tmp) / "layout.json"
        server.SETTINGS_PATH = Path(tmp) / "settings.json"
        server.PRESETS_PATH = Path(tmp) / "presets.json"
        assert client.post("/api/effect/plasma").is_success
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        page = browser.new_page(reduced_motion="reduce")
        page.clock.install()
        page.route("**/*", route_request)
        page.route_web_socket("**/ws", lambda ws: sockets.append(ws))
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=7000)
        badge = page.locator("#ws-banner")
        speed = page.get_by_role("slider", name="Speed")
        initial_center = page.evaluate("window.__aurora.getEntry('fan-1').center.toArray()")
        sockets[0].send(bytes([200, 0, 0] * 92))
        expect(badge).to_be_hidden()
        assert len(reads) == 1

        # Leave a local range draft while a second controller swaps a mount
        # and changes the server value of the same program during the outage.
        speed.evaluate("""el => {
          el.focus();
          el.value = '0.9';
          el.dispatchEvent(new Event('input', {bubbles: true}));
        }""")
        sockets[0].close()
        expect(badge).to_contain_text("waiting for frames")
        swap = {"uid": "fan-1", "slot": "deck-1", "swapWith": "fan-3"}
        assert client.post("/api/layout/unit", json=swap).is_success
        assert client.post("/api/params?effect=plasma", json={"speed": 1.4, "scale": 3.1}).is_success
        page.clock.fast_forward(1800)
        assert len(sockets) == 2
        sockets[1].send(bytes([0, 200, 0] * 92))
        expect(page.get_by_role("button", name="fan-1 in deck-1, 8 LEDs")).to_be_visible(timeout=2500)
        assert page.evaluate("window.__aurora.getEntry('fan-1').center.toArray()") != initial_center
        expect(badge).to_be_hidden()
        expect(speed).to_have_value("0.9")
        expect(speed).to_be_focused()
        expect(page.get_by_role("slider", name="Scale")).to_have_value("3.1")
        assert len(reads) == 2 and not writes
        sockets[1].send(bytes([0, 0, 200] * 92))
        expect(page.locator(".tree-row .swatch").first).to_have_css("background-color", "rgb(0, 0, 200)")
        assert len(reads) == 2

        # A permanently pending readback times out visibly; resuming frame
        # transport does not establish that layout is current.
        hold_read = True
        sockets[1].close()
        expect(badge).to_contain_text("waiting for frames")
        page.clock.fast_forward(1800)
        assert len(sockets) == 3
        sockets[2].send(bytes([180, 0, 0] * 92))
        expect(badge).to_contain_text("Refreshing preview state")
        page.clock.fast_forward(5300)
        expect(badge).to_contain_text("state refresh failed")
        assert len(reads) == 3 and not writes and not errors
        expect(page.get_by_role("button", name="fan-1 in deck-1, 8 LEDs")).to_be_visible()
        expect(speed).to_have_value("0.9")
        reads[-1].abort()  # Release Playwright's intercepted route after the app's timeout.

        # A later successful recovery can rebuild the selected inspector
        # without discarding uncommitted typed calibration or sending it.
        hold_read = False
        page.get_by_role("button", name="fan-1 in deck-1, 8 LEDs").press("Enter")
        rotation = page.get_by_role("spinbutton", name="Ring rotation, degrees")
        rotation.press("Control+a")
        rotation.press("3")
        rotation.press("7")
        expect(rotation).to_be_focused()
        expect(rotation).to_have_value("37")
        assert writes == ["/api/identify/fan-1"], writes
        sockets[2].close()
        expect(badge).to_contain_text("waiting for frames")
        assert client.post("/api/layout/unit", json={
            "uid": "fan-1", "slot": "top-2", "swapWith": "fan-3",
        }).is_success
        page.clock.fast_forward(1800)
        assert len(sockets) == 4
        sockets[3].send(bytes([0, 100, 0] * 92))
        expect(page.get_by_role("combobox", name="Mount slot")).to_have_value("top-2")
        expect(rotation).to_be_focused()
        expect(rotation).to_have_value("37")
        expect(badge).to_be_hidden()
        assert len(reads) == 4 and writes == ["/api/identify/fan-1"], (len(reads), writes, errors)

        # A later user action can already complete a newer full readback
        # before a held recovery snapshot arrives. Do not rewind its geometry.
        hold_read = True
        sockets[3].close()
        expect(badge).to_contain_text("waiting for frames")
        page.clock.fast_forward(1800)
        assert len(sockets) == 5
        sockets[4].send(bytes([100, 100, 0] * 92))
        expect(badge).to_contain_text("Refreshing preview state")
        assert len(reads) == 5
        old_snapshot = client.get("/api/state").json()
        hold_read = False
        assert client.post("/api/layout/unit", json=swap).is_success
        helix = page.locator('#effects [data-name="helix"]')
        helix.evaluate("el => el.click()")  # keep the ongoing number edit focused
        expect(helix).to_have_attribute("aria-pressed", "true")
        expect(page.get_by_role("combobox", name="Mount slot")).to_have_value("deck-1")
        reads[-2].fulfill(json=old_snapshot)
        expect(badge).to_be_hidden()
        expect(page.get_by_role("combobox", name="Mount slot")).to_have_value("deck-1")
        expect(helix).to_have_attribute("aria-pressed", "true")
        assert len(reads) == 6 and writes == ["/api/identify/fan-1", "/api/effect/helix"]
        # Once the operator actually leaves the input, commit the restored
        # draft normally, even if they did not type more after recovery.
        rotation.press("Tab")
        with page.expect_response("**/api/layout/unit") as saved:
            page.clock.fast_forward(250)
        assert saved.value.ok
        expect(rotation).to_have_value("37")
        assert next(unit for unit in server.Layout.load(server.LAYOUT_PATH).units
                    if unit.uid == "fan-1").rotation_deg == 37
        assert writes.count("/api/layout/unit") == 1 and not errors
        browser.close()


if __name__ == "__main__":
    main()
