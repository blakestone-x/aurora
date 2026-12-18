"""Optional offline Chromium check of renderer and module-load startup errors."""
import os
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora.server import STATIC, state


def main():
    with sync_playwright() as pw:
        for no_webgl in (True, False):
            browser = pw.chromium.launch(
                executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"),
                args=["--disable-webgl"] if no_webgl else [],
            )
            page = browser.new_page(reduced_motion="reduce")
            roots, calls, errors = [], [], []

            def respond(route):
                path = urlsplit(route.request.url).path
                if path == "/":
                    roots.append(path)
                    route.fulfill(path=STATIC / "index.html")
                elif path == "/static/app.js" and not no_webgl and len(roots) == 1:
                    route.abort()
                elif path.startswith("/static/"):
                    route.fulfill(path=STATIC / path.removeprefix("/static/"))
                elif path == "/api/state":
                    calls.append(path)
                    route.fulfill(json=state())
                elif path == "/api/presets":
                    calls.append(path)
                    route.fulfill(json={"presets": []})
                else:
                    route.abort()

            page.route("**/*", respond)
            page.route_web_socket("**/ws", lambda ws: None)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto("http://aurora.test/")
            if no_webgl:
                assert not page.evaluate("!!document.createElement('canvas').getContext('webgl2')")
            reason = "WebGL" if no_webgl else "Could not start Aurora"
            notice = page.locator("#startup [role=status]")
            reload = page.get_by_role("button", name="Reload console")
            try:
                expect(notice).to_contain_text(reason, timeout=2500)
            except AssertionError as error:
                raise AssertionError(f"Startup console errors: {errors}; state requests: {calls}") from error
            expect(reload).to_be_focused()
            assert page.locator("#shell").evaluate("el => el.inert")
            assert not calls, calls
            assert not errors, errors

            with page.expect_navigation(wait_until="domcontentloaded"):
                page.keyboard.press("Enter")
            assert len(roots) == 2, roots
            if no_webgl:
                expect(notice).to_contain_text("WebGL", timeout=2500)
                expect(reload).to_be_focused()
                assert not calls, calls
            else:
                page.wait_for_function("!!window.__aurora", timeout=5000)
                expect(notice).to_be_hidden()
                assert not page.locator("#shell").evaluate("el => el.inert")
                assert calls == ["/api/state", "/api/presets"], calls
            assert not errors, errors
            browser.close()


if __name__ == "__main__":
    main()
