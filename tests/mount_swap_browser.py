"""Optional: python -m tests.mount_swap_browser with Playwright and Chromium.

Hold a real preview-mode mount save while the operator selects another fan.
"""
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora import server


def main():
    changes = []
    errors = []
    client = TestClient(server.app)
    server.layout = server.Layout.default_from_led_ids(server.FALLBACK_LED_IDS)
    server.engine = server.Engine(server.bridge, server.layout)
    slots = {fan.uid: fan.slot for fan in server.layout.units}
    first, second = "fan-0", "fan-1"

    def respond(route):
        path = urlsplit(route.request.url).path
        if path == "/api/layout/unit":
            changes.append(route)
            if len(changes) == 2:
                finish_swap(route, second, slots[second], first)
            if len(changes) == 3:
                finish_flip(route, True)
        elif path == "/api/presets":
            route.fulfill(json={"presets": []})
        elif path.startswith(("/api/identify/", "/static/")) or path in ("/", "/api/state"):
            result = client.request(route.request.method, path)
            route.fulfill(status=result.status_code, body=result.content,
                          content_type=result.headers["content-type"])
        else:
            route.abort()

    def finish_swap(route, uid, slot, partner):
        patch = route.request.post_data_json
        assert patch == {"uid": uid, "slot": slot, "swapWith": partner}, patch
        result = client.post("/api/layout/unit", json=patch)
        assert result.status_code == 200, result.text
        route.fulfill(json=result.json())

    def finish_flip(route, flipped):
        patch = route.request.post_data_json
        assert patch == {"uid": second, "flipped": flipped}, patch
        result = client.post("/api/layout/unit", json=patch)
        assert result.status_code == 200, result.text
        route.fulfill(json=result.json())

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.LAYOUT_PATH = Path(tmp) / "layout.json"
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        page = browser.new_page(reduced_motion="reduce")
        page.on("pageerror", lambda err: errors.append(err))
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda ws: None)
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=5000)
        page.get_by_role("button", name=f"{first} in {slots[first]}, 8 LEDs").click()
        mount = page.get_by_label("Mount slot")
        mount.select_option(slots[second])
        page.get_by_role("button", name=f"{second} in {slots[second]}, 8 LEDs").click()
        expect(mount).to_have_value(slots[second])
        assert len(changes) == 1, len(changes)
        finish_swap(changes[0], first, slots[second], second)
        selected = page.get_by_role("button", name=f"{second} in {slots[first]}, 8 LEDs")
        expect(selected).to_have_class(re.compile(r"\bactive\b"))
        expect(mount).to_have_value(slots[first], timeout=1500)
        expect(page.locator("#readout")).to_contain_text(f"slot {slots[first]}")
        expect(mount.locator(f'option[value="{slots[second]}"]')).to_have_text(f"{slots[second]} ⇄ {first}")

        # Reverse the swap from the refreshed inspector without reselecting.
        mount.select_option(slots[second])
        expect(mount.locator("option:checked")).to_have_text(slots[second])
        assert len(changes) == 2, len(changes)
        assert {fan.uid: fan.slot for fan in server.Layout.load(server.LAYOUT_PATH).units} == slots
        flip = page.get_by_role("checkbox", name="Ring direction flipped")
        flip.focus()
        original = flip.element_handle()
        page.keyboard.press("Space")
        page.wait_for_function("(control) => !control.isConnected", arg=original)
        expect(flip).to_be_checked()
        expect(flip).to_be_focused(timeout=1500)

        # A pending calibration save must not steal focus back once the
        # operator has tabbed to another control.
        original = flip.element_handle()
        page.keyboard.press("Space")
        page.focus("#sweep-btn")
        assert len(changes) == 4, len(changes)
        finish_flip(changes[3], False)
        page.wait_for_function("(control) => !control.isConnected", arg=original)
        expect(flip).not_to_be_checked()
        expect(page.locator("#sweep-btn")).to_be_focused()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
