"""Optional Chromium smoke test for recovering cold start after a state read fails."""
import os
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora.server import STATIC, state


def main():
    attempts, posts, errors, held = [], [], [], []

    def respond(route):
        path = urlsplit(route.request.url).path
        if route.request.method == "POST":
            posts.append(path)
            route.fulfill(json={"ok": True})
        elif path == "/api/state":
            attempts.append(path)
            if len(attempts) == 1:
                route.fulfill(status=503, json={"error": "temporarily unavailable"})
            elif len(attempts) == 3:
                route.fulfill(json=state())
            else:
                held.append(route)  # Leave pending until the app aborts it.
        elif path == "/api/presets":
            held.append(route)  # Also hold optional presets past the startup deadline.
        elif path.startswith("/static/"):
            route.fulfill(path=STATIC / path.removeprefix("/static/"))
        elif path == "/":
            route.fulfill(path=STATIC / "index.html")
        else:
            route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        page = browser.new_page(reduced_motion="reduce")
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda ws: None)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto("http://aurora.test/")

        retry = page.get_by_role("button", name="Retry connection")
        message = page.locator("#startup [role=status]")
        expect(message).to_contain_text("Could not load Aurora", timeout=2000)
        expect(retry).to_be_focused()
        assert page.locator("#shell").evaluate("el => el.inert")
        page.keyboard.press("f")  # Global commands cannot reach uninitialized state.
        expect(retry).to_be_focused()

        with page.expect_event("requestfailed", predicate=lambda r: r.url.endswith("/api/state"),
                               timeout=10000):
            page.keyboard.press("Enter")
            expect(retry).to_be_disabled()
        expect(message).to_contain_text("Could not load Aurora")
        expect(retry).to_be_focused()

        with page.expect_event("requestfailed", predicate=lambda r: r.url.endswith("/api/presets"),
                               timeout=10000):
            with page.expect_response("**/api/state") as recovered:
                page.keyboard.press("Enter")
            assert recovered.value.ok
        page.wait_for_function("!!window.__aurora", timeout=5000)
        expect(page.locator("#startup")).to_be_hidden()
        assert not page.locator("#shell").evaluate("el => el.inert")
        expect(page.get_by_role("button", name="Wavefront", pressed=True)).to_be_focused()
        expect(page.locator("#preset-list")).to_contain_text("Preset list unavailable")
        expect(page.get_by_role("navigation", name="Lighting units").get_by_role("button").first).to_be_visible()
        assert len(attempts) == 3, attempts
        assert not posts, posts
        assert not errors, errors
        assert len(held) == 2, held
        # Release the interception fixtures only after Chromium observed
        # both renderer-driven aborts; no synthetic response was delivered.
        for route in held:
            route.abort()
        browser.close()


if __name__ == "__main__":
    main()
