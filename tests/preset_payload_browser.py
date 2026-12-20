"""Optional hardware-free Chromium regression for malformed preset responses."""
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
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.PRESETS_PATH = Path(tmp) / "presets.json"
        assert client.post("/api/presets", json={"name": "Fictional look"}).is_success
        original = server.PRESETS_PATH.read_bytes()
        valid = client.get("/api/presets").json()
        row = valid["presets"][0]
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        for width in (1440, 390):
            reads, writes, errors = [], [], []

            def respond(route):
                req = route.request
                url = urlsplit(req.url)
                if url.hostname != "aurora.test":
                    route.abort()
                    return
                if req.method != "GET":
                    writes.append((req.method, url.path))
                    route.abort()
                    return
                if url.path == "/api/presets":
                    reads.append(url.path)
                    payloads = [
                        {"presets": [row, None]},
                        {"presets": [row, row]} if width == 1440 else
                        {"presets": [{"name": "", "effect": "wavefront"}]},
                        valid if width == 1440 else {"presets": []},
                    ]
                    route.fulfill(status=200, json=payloads[len(reads) - 1])
                    return
                result = client.get(url.path)
                route.fulfill(status=result.status_code, body=result.content,
                              content_type=result.headers["content-type"])

            page = browser.new_page(reduced_motion="reduce", has_touch=width == 390,
                                    viewport={"width": width, "height": 900})
            page.route("**/*", respond)
            page.route_web_socket("**/ws", lambda _ws: None)
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("console", lambda msg: errors.append(msg.text)
                    if msg.type == "error" and "Aurora startup failed" in msg.text else None)
            page.goto("http://aurora.test/")
            try:
                page.wait_for_function("!!window.__aurora", timeout=7000)
            except Exception as exc:
                status = page.locator("#startup-status").text_content()
                raise AssertionError(f"Corrupt preset response prevented startup: {status}; {errors}") from exc
            expect(page.locator("#startup")).to_be_hidden()
            assert page.locator("#shell").evaluate("el => !el.inert")
            retry = page.get_by_role("button", name="Retry preset list")
            status = page.locator("#preset-status")
            expect(status).to_contain_text("Preset list unavailable")
            expect(retry).to_be_visible()
            expect(page.locator(".preset-apply")).to_have_count(0)
            name = page.get_by_role("textbox", name="Preset name")
            name.fill("Unsubmitted look")

            if width == 390:
                retry.tap()
            else:
                retry.focus()
                page.keyboard.press("Enter")
            expect(status).to_contain_text("Preset list unavailable")
            expect(page.locator(".preset-apply")).to_have_count(0)
            retry.focus()
            page.keyboard.press("Enter")
            expect(retry).to_be_hidden()
            if width == 1440:
                expect(page.get_by_role("button", name="Apply preset Fictional look")).to_be_focused()
            else:
                expect(page.locator("#preset-rows")).to_contain_text("no presets")
                expect(name).to_be_focused()
            expect(name).to_have_value("Unsubmitted look")
            assert len(reads) == 3 and not writes and not errors, (reads, writes, errors)
            assert server.PRESETS_PATH.read_bytes() == original
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
