"""Optional: python -m tests.sweep_browser with Playwright and Chromium.

Exercise both Sweep controls with intercepted failures and a real simulator retry.
"""
import json
import os
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora import server


def main():
    calls, sockets, errors = [], [], []
    client = TestClient(server.app)

    def respond(route):
        path = urlsplit(route.request.url).path
        if path == "/api/sweep":
            payload = route.request.post_data_json
            calls.append(payload)
            if len(calls) == 1:
                route.fulfill(status=503, json={"ok": False})
            elif len(calls) == 2:
                route.abort()
            else:
                response = client.post(path, json=payload)
                route.fulfill(status=response.status_code, json=response.json())
        elif path == "/api/presets":
            route.fulfill(json={"presets": []})
        elif path.startswith("/static/") or path in ("/", "/api/state"):
            response = client.get(path)
            route.fulfill(status=response.status_code, body=response.content,
                          content_type=response.headers["content-type"])
        else:
            route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        page = browser.new_page(reduced_motion="reduce")
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda sock: sockets.append(sock))
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=5000)
        notice = page.locator("#toasts .err")
        overlay = page.locator("#overlay-tag")
        warning = "could not confirm calibration sweep"

        with page.expect_response("**/api/sweep") as refused:
            page.locator("#sweep-btn").click()
        assert refused.value.status == 503
        expect(notice).to_have_text(warning, timeout=1500)
        expect(overlay).to_be_hidden()
        expect(notice).to_have_count(0)  # Require a separate warning for the dropped request.

        page.keyboard.press("Control+k")
        page.locator("#pal-input").fill("run sweep")
        with page.expect_event("requestfailed", predicate=lambda r: r.url.endswith("/api/sweep")):
            page.keyboard.press("Enter")
        expect(notice).to_have_count(1)
        expect(notice).to_have_text(warning)
        expect(overlay).to_be_hidden()

        with page.expect_response("**/api/sweep") as accepted:
            page.locator("#sweep-btn").click()
        assert accepted.value.ok
        # Only the stream tells the preview a calibration overlay is active.
        expect(overlay).to_be_hidden()
        meta = json.loads(server.engine.meta_json())
        assert meta["mode"] == "sweep", meta
        assert len(sockets) == 1, len(sockets)
        sockets[0].send(json.dumps(meta))
        expect(overlay).to_contain_text("SWEEP")
        assert calls == [{"per_unit": 3}] * 3, calls
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
