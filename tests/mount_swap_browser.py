"""Optional: python -m tests.mount_swap_browser with Playwright and Chromium.

Exercise real preview-mode layout saves, focus, and interrupted requests.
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
    identifies = []
    errors = []
    failure = None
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
            if len(changes) > 4:
                if failure == "post":
                    route.abort()
                else:
                    finish_flip(route, len(changes) in (6, 8), lost_reply=(failure == "reply"))
        elif path == "/api/state" and failure == "refresh":
            route.fulfill(status=503, json={"error": "busy"})
        elif path == "/api/presets":
            route.fulfill(json={"presets": []})
        elif path.startswith(("/api/identify/", "/api/effect/", "/static/")) or path in ("/", "/api/state"):
            if path.startswith("/api/identify/"):
                identifies.append(path)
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

    def finish_flip(route, flipped, *, lost_reply=False):
        patch = route.request.post_data_json
        assert patch == {"uid": second, "flipped": flipped}, patch
        result = client.post("/api/layout/unit", json=patch)
        assert result.status_code == 200, result.text
        if lost_reply:
            route.abort()
        else:
            route.fulfill(json=result.json())

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.LAYOUT_PATH = Path(tmp) / "layout.json"
        server.SETTINGS_PATH = Path(tmp) / "settings.json"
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
        second_row = page.get_by_role("button", name=f"{second} in {slots[second]}, 8 LEDs")
        second_row.press("Enter")
        expect(second_row).to_be_focused()
        expect(mount).to_have_value(slots[second])
        assert len(changes) == 1, len(changes)
        finish_swap(changes[0], first, slots[second], second)
        selected = page.get_by_role("button", name=f"{second} in {slots[first]}, 8 LEDs")
        expect(selected).to_have_class(re.compile(r"\bactive\b"))
        expect(selected).to_be_focused(timeout=1500)
        expect(selected).to_have_attribute("aria-pressed", "true")
        expect(page.get_by_role("button", name=f"{first} in {slots[second]}, 8 LEDs")).to_have_attribute("aria-pressed", "false")
        expect(mount).to_have_value(slots[first], timeout=1500)
        expect(page.locator("#readout")).to_contain_text(f"slot {slots[first]}")
        expect(mount.locator(f'option[value="{slots[second]}"]')).to_have_text(f"{slots[second]} ⇄ {first}")

        # Reverse the swap from the refreshed inspector without reselecting.
        mount.focus()
        original_mount = mount.element_handle()
        mount.select_option(slots[second])
        page.wait_for_function("(control) => !control.isConnected", arg=original_mount)
        expect(mount.locator("option:checked")).to_have_text(slots[second])
        assert len(changes) == 2, len(changes)
        expect(mount).to_be_focused()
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

        notice = page.locator("#toasts .toast:not(.out)")
        warning = "could not confirm layout change — showing server layout"
        failure = "post"
        flip.focus()
        page.keyboard.press("Space")
        try:
            expect(notice).to_have_text(warning, timeout=1500)
        except AssertionError as exc:
            raise AssertionError(f"Lost POST feedback missing; browser errors: {errors}") from exc
        expect(notice).to_have_class("toast err")
        expect(flip).not_to_be_checked()
        expect(flip).to_be_focused()

        # The server can save a request even if its response never arrives.
        failure = "reply"
        original = flip.element_handle()
        page.keyboard.press("Space")
        page.wait_for_function("(control) => !control.isConnected", arg=original)
        expect(notice).to_have_text(warning)
        expect(flip).to_be_checked()

        failure = "refresh"
        page.keyboard.press("Space")
        expect(notice).to_have_text("layout saved — refresh to update preview")
        expect(notice).to_have_class("toast info")
        expect(page.locator("#readout")).to_contain_text("flip Y")
        assert not next(fan for fan in server.Layout.load(server.LAYOUT_PATH).units
                        if fan.uid == second).flipped

        failure = None
        page.keyboard.press("Space")
        expect(notice).to_have_text("layout saved")
        expect(notice).to_have_class("toast ok")
        expect(flip).to_be_checked()
        assert len(changes) == 8, len(changes)

        # Another controller swaps the fans. Choosing an effect here reads
        # the new state even without any layout messages on the socket.
        before_center = page.evaluate("(uid) => window.__aurora.getEntry(uid).center.toArray()", second)
        identifies_before = len(identifies)
        response = client.post("/api/layout/unit", json={
            "uid": second, "slot": slots[first], "swapWith": first,
        })
        assert response.is_success, response.text
        plasma = page.locator('#effects [data-name="plasma"]')
        plasma.press("Enter")
        expect(plasma).to_have_attribute("aria-pressed", "true")
        page.wait_for_function("""([uid, slot]) => window.__aurora.state().layout.units
            .find(unit => unit.uid === uid).slot === slot""", arg=[second, slots[first]])
        observed = page.get_by_role("button", name=f"{second} in {slots[first]}, 8 LEDs")
        expect(observed).to_have_attribute("aria-pressed", "true", timeout=2000)
        expect(mount).to_have_value(slots[first])
        expect(page.locator("#readout")).to_contain_text(f"slot {slots[first]}")
        assert page.evaluate("(uid) => window.__aurora.getEntry(uid).center.toArray()", second) != before_center
        expect(plasma).to_be_focused()
        assert len(identifies) == identifies_before, identifies
        assert len(changes) == 8, changes
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
