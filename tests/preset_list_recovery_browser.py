"""Optional: python -m tests.preset_list_recovery_browser with cached Chromium."""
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
    for width in (1440, 390):
        served, reads, writes, errors = [], [], [], []

        def respond(route):
            req = route.request
            url = urlsplit(req.url)
            if url.hostname != "aurora.test":
                route.abort()
                return
            if req.method != "GET":
                writes.append((req.method, url.path))
            if url.path == "/":
                served.append(route)
            if url.path == "/api/presets":
                reads.append(route)
                if len(reads) == 1:
                    route.abort()
                    return
                if len(reads) == 2:
                    return
            result = client.request(req.method, url.path)
            route.fulfill(status=result.status_code, body=result.content,
                          content_type=result.headers["content-type"])

        with TemporaryDirectory() as tmp, sync_playwright() as pw:
            server.PRESETS_PATH = Path(tmp) / "presets.json"
            assert client.post("/api/presets", json={"name": "Synthetic look"}).is_success
            original = server.PRESETS_PATH.read_bytes()
            browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
            touch = width == 390
            page = browser.new_page(reduced_motion="reduce", has_touch=touch,
                                    viewport={"width": width, "height": 900})
            page.clock.install()
            page.route("**/*", respond)
            page.route_web_socket("**/ws", lambda _ws: None)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto("http://aurora.test/")
            page.wait_for_function("!!window.__aurora", timeout=7000)
            status = page.locator("#preset-list")
            expect(status).to_contain_text("Preset list unavailable")
            name = page.get_by_role("textbox", name="Preset name")
            name.fill("Unsubmitted name")
            retry = page.get_by_role("button", name="Retry preset list")
            expect(retry).to_be_visible(timeout=2000)
            with page.expect_request("**/api/presets"):
                if touch:
                    retry.tap()
                else:
                    retry.press("Enter")
            expect(retry).to_have_attribute("aria-disabled", "true")
            retry.press("Enter")
            expect(status).to_contain_text("Loading presets")
            assert len(reads) == 2, len(reads)
            if touch:
                reads[-1].fulfill(status=503, json={"error": "Library temporarily unavailable"})
                expect(status).to_contain_text("Library temporarily unavailable")
            else:
                with page.expect_event("requestfailed", predicate=lambda req: req.url.endswith("/api/presets")):
                    page.clock.fast_forward(5300)
                expect(status).to_contain_text("Preset list unavailable")
                reads[-1].abort()
            expect(retry).to_be_enabled()
            retry.press("Enter")
            applied = page.get_by_role("button", name="Apply preset Synthetic look")
            expect(applied).to_be_visible()
            expect(retry).to_be_hidden()
            expect(applied).to_be_focused()
            expect(name).to_have_value("Unsubmitted name")
            assert len(served) == 1 and len(reads) == 3 and not writes and not errors
            assert server.PRESETS_PATH.read_bytes() == original
            browser.close()


if __name__ == "__main__":
    main()
