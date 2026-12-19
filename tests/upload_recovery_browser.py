"""Optional: python -m tests.upload_recovery_browser with cached Chromium."""
import os
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from PIL import Image
from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora import server


def main():
    client = TestClient(server.app)
    uploads, state_reads, errors = [], [], []
    hold_read = False
    buf = BytesIO()
    Image.new("RGB", (8, 8), "#12a070").save(buf, format="PNG")
    file = {"name": "synthetic.png", "mimeType": "image/png", "buffer": buf.getvalue()}

    def respond(route):
        req = route.request
        url = urlsplit(req.url)
        if url.hostname != "aurora.test":
            route.abort()
            return
        if url.path == "/api/image":
            uploads.append(route)
            # Exercise the actual parser/engine while holding only the first
            # HTTP response: timeout does not roll back the accepted upload.
            result = client.post("/api/image", files={"file": (
                file["name"], file["buffer"], file["mimeType"],
            )})
            assert result.is_success
            if len(uploads) == 1:
                return
        elif url.path == "/api/state":
            state_reads.append(route)
            if hold_read:
                return
            result = client.get("/api/state")
        else:
            result = client.request(req.method, url.path)
        route.fulfill(status=result.status_code, body=result.content,
                      content_type=result.headers["content-type"])

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.SETTINGS_PATH = Path(tmp) / "settings.json"
        server.PRESETS_PATH = Path(tmp) / "presets.json"
        assert client.post("/api/effect/wavefront").is_success
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        page = browser.new_page(reduced_motion="reduce", has_touch=True, viewport={"width": 390, "height": 900})
        page.clock.install()
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda _ws: None)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=7000)
        upload = page.get_by_role("button", name="Upload image or GIF")
        image = page.locator('#effects [data-name="image"]')

        def choose(touch=False):
            with page.expect_file_chooser() as dialog:
                if touch:
                    upload.tap()
                else:
                    upload.press("Space")
            with page.expect_request("**/api/image"):
                dialog.value.set_files(file)
            expect(upload).to_be_disabled()

        choose(touch=True)
        try:
            with page.expect_event("requestfailed", predicate=lambda req: req.url.endswith("/api/image"),
                                   timeout=3500):
                page.clock.fast_forward(31000)
        except Exception as error:
            raise AssertionError("A held upload still locks its chooser after 31 seconds") from error
        expect(upload).to_be_enabled()
        expect(upload).to_contain_text("could not confirm upload")
        expect(image).to_have_attribute("aria-pressed", "true")
        expect(upload).to_be_focused()
        assert len(uploads) == 1 and len(state_reads) == 2
        assert server.engine.current()["effect"] == "image"
        uploads[0].abort()  # release interception after observing browser abort

        hold_read = True
        with page.expect_request("**/api/state"):
            choose()
        with page.expect_event("requestfailed", predicate=lambda req: req.url.endswith("/api/state"),
                               timeout=3500):
            page.clock.fast_forward(5500)
        expect(upload).to_be_enabled()
        expect(upload).to_contain_text("image loaded — refresh to update controls")
        assert len(uploads) == 2 and len(state_reads) == 3
        state_reads[-1].abort()

        # A deliberate later attempt can use the chooser; no retry was sent
        # automatically, and neither timeout forced a console reload.
        hold_read = False
        choose()
        expect(upload).to_be_enabled()
        expect(upload).to_contain_text("drop or click")
        assert len(uploads) == 3 and len(state_reads) == 4

        # A delayed upload readback cannot restore an older effect after
        # a later deliberate effect choice is independently confirmed.
        hold_read = True
        with page.expect_request("**/api/state"):
            choose()
        end = monotonic() + 2
        while len(state_reads) < 5 and monotonic() < end:
            page.wait_for_timeout(40)
        assert len(state_reads) == 5
        held = state_reads[-1]
        snapshot = client.get("/api/state").json()
        assert snapshot["engine"]["effect"] == "image"
        hold_read = False
        helix = page.locator('#effects [data-name="helix"]')
        helix.press("Enter")
        expect(helix).to_have_attribute("aria-pressed", "true")
        assert len(state_reads) == 6
        held.fulfill(json=snapshot)
        expect(upload).to_be_enabled()
        expect(helix).to_have_attribute("aria-pressed", "true")
        expect(helix).to_be_focused()
        assert len(uploads) == 4 and not errors
        browser.close()


if __name__ == "__main__":
    main()
