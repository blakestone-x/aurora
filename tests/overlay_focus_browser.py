"""Optional: python -m tests.overlay_focus_browser with Playwright and Chromium.

Exercise the real modal keyboard handlers with synthetic simulator responses.
"""
import os
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora.server import STATIC, state


def main():
    posts, errors = [], []

    def respond(route):
        path = urlsplit(route.request.url).path
        if route.request.method == "POST":
            posts.append(path)
            route.fulfill(json={"ok": True})
        elif path == "/api/state":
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
        page = browser.new_page(reduced_motion="reduce")
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda ws: None)
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=5000)
        opener = page.locator("#sweep-btn")
        opener.focus()
        page.keyboard.press("Control+k")
        palette = page.get_by_role("dialog", name="Command palette")
        field = palette.get_by_role("combobox")
        expect(field).to_be_focused()

        def tab_targets(control):
            targets = []
            for key in ("Tab", "Shift+Tab"):
                control.focus()
                page.keyboard.press(key)
                targets.append(control.evaluate("""el => el === document.activeElement ? 'inside' :
                    (document.activeElement.id || document.activeElement.tagName)"""))
            return targets

        palette_targets = tab_targets(field)
        expect(palette).to_be_visible()
        field.focus()
        page.keyboard.press("Escape")
        expect(palette).to_be_hidden()
        expect(opener).to_be_focused()

        # Closing returns to the opener and releases normal page navigation.
        page.keyboard.press("Tab")
        next_button = page.locator("#stop-calibration-btn")
        expect(next_button).to_be_focused()

        page.keyboard.press("?")
        help_dialog = page.get_by_role("dialog", name="Keyboard shortcuts")
        box = help_dialog.locator(".keys-box")
        expect(box).to_be_focused()
        help_targets = tab_targets(box)
        expect(help_dialog).to_be_visible()
        box.focus()
        page.keyboard.press("Escape")
        expect(help_dialog).to_be_hidden()
        expect(next_button).to_be_focused()

        assert (palette_targets, help_targets) == (["inside", "inside"], ["inside", "inside"]), (
            palette_targets, help_targets
        )

        page.keyboard.press("?")
        help_dialog.click(position={"x": 8, "y": 8})
        expect(help_dialog).to_be_hidden()
        expect(next_button).to_be_focused()

        page.keyboard.press("Control+k")
        palette.click(position={"x": 8, "y": 8})
        expect(palette).to_be_hidden()
        expect(next_button).to_be_focused()

        page.keyboard.press("Control+k")
        field.fill("run sweep")
        # A composing Enter confirms text, not a calibration command.
        field.dispatch_event("keydown", {
            "key": "Enter", "isComposing": True, "bubbles": True, "cancelable": True,
        })
        expect(field).to_be_focused()
        assert not posts, posts
        with page.expect_response("**/api/sweep"):
            page.keyboard.press("Enter")
        expect(palette).to_be_hidden()
        expect(next_button).to_be_focused()
        assert posts == ["/api/sweep"], posts
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
