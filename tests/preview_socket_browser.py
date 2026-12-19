"""Optional: python -m tests.preview_socket_browser with Playwright and Chromium.

Serve the preview UI on synthetic HTTP and HTTPS origins, with no network or SDK.
"""
import json
import os
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora.server import STATIC, state


def main():
    def respond(route):
        path = urlsplit(route.request.url).path
        if path == "/api/state":
            route.fulfill(json=state())
        elif path == "/api/presets":
            route.fulfill(json={"presets": []})
        elif path.startswith("/static/"):
            route.fulfill(path=STATIC / path.removeprefix("/static/"))
        elif path == "/":
            route.fulfill(path=STATIC / "index.html")
        else:
            route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        for page_url, socket_url, width in (
            ("https://aurora.test:9443/", "wss://aurora.test:9443/ws", 1440),
            ("http://aurora.test:8321/", "ws://aurora.test:8321/ws", 390),
        ):
            opened, errors = [], []
            touch = width == 390
            page = browser.new_page(
                reduced_motion="reduce", viewport={"width": width, "height": 900},
                has_touch=touch,
            )
            page.clock.install()
            page.route("**/*", respond)
            page.on("pageerror", lambda err: errors.append(str(err)))

            page.route_web_socket("**/ws", lambda sock: opened.append(sock))
            page.goto(page_url)
            page.wait_for_function("!!window.__aurora", timeout=5000)
            assert [sock.url for sock in opened] == [socket_url], [
                sock.url for sock in opened
            ]
            banner = page.locator("#ws-banner")
            expect(banner).to_be_visible()
            # Exercise both actual client decoders after the page is ready.
            opened[0].send(json.dumps({
                "type": "meta", "effect": "plasma",
                "params": {"speed": 0.5, "scale": 2.0, "sat": 1.0},
            }))
            expect(page.locator("#effects .active")).to_have_attribute("data-name", "plasma")
            expect(banner).to_be_visible()  # meta alone is not a preview
            opened[0].send(bytes([255, 0, 0] * 92))
            expect(page.locator(".tree-row .swatch").first).to_have_css(
                "background-color", "rgb(255, 0, 0)"
            )
            expect(banner).to_be_hidden()

            # Show Mode hides the header but must still warn about a stall.
            if touch:
                page.get_by_role("button", name="Enter Show Mode").tap()
            else:
                page.keyboard.press("f")
            expect(page.locator("#statusbar")).to_be_hidden()
            expect(banner).to_be_hidden()

            # Keep the transport open and deliver only metadata, not pixels.
            # A healthy socket is not proof the preview is still moving.
            opened[0].send(json.dumps({"type": "meta", "effect": "plasma"}))
            page.clock.fast_forward(8500)
            expect(banner).to_be_visible(timeout=2000)
            expect(page.locator("#t-ws")).to_have_text("—")
            sx = page.locator("#scene").bounding_box()
            bx = banner.bounding_box()
            assert bx is not None and sx is not None
            assert sx["x"] <= bx["x"] < bx["x"] + bx["width"] <= sx["x"] + sx["width"]
            assert sx["y"] <= bx["y"] < bx["y"] + bx["height"] <= sx["y"] + sx["height"]
            if touch:
                # The warning must not steal focus or block the exit button.
                exit_button = page.get_by_role("button", name="Exit Show Mode")
                expect(exit_button).to_be_focused()
                exit_button.tap()
            else:
                page.keyboard.press("Escape")
            expect(page.locator("#statusbar")).to_be_visible()
            expect(banner).to_be_visible()
            expect(page.get_by_text("Preview waiting for frames…", exact=True)).to_have_count(1)
            if touch:
                enter_button = page.get_by_role("button", name="Enter Show Mode")
                expect(enter_button).to_be_focused()
                enter_button.tap()
            else:
                page.keyboard.press("f")
            expect(page.locator("#statusbar")).to_be_hidden()
            expect(banner).to_be_visible()
            expect(page.locator(".tree-row .swatch").first).to_have_css(
                "background-color", "rgb(255, 0, 0)"
            )

            # The next socket open (and its metadata) must not clear the
            # warning. A real legacy RGB frame can restore the view.
            page.clock.fast_forward(1800)
            assert len(opened) == 2
            opened[1].send(json.dumps({"type": "meta", "effect": "plasma"}))
            expect(banner).to_be_visible(timeout=1000)
            opened[1].send(json.dumps({
                "type": "frame", "colors": [0, 255, 0] * 92,
            }))
            expect(banner).to_be_hidden(timeout=2000)
            expect(page.locator(".tree-row .swatch").first).to_have_css(
                "background-color", "rgb(0, 255, 0)"
            )
            assert not errors, errors
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
