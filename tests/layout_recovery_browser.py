"""Optional: python -m tests.layout_recovery_browser with cached Chromium.

Run the real console and FastAPI routes in a synthetic disposable profile.
"""
import importlib
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright


def main():
    changes, errors = [], []
    os.environ["AURORA_SIMULATE"] = "1"
    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        copy = Path(tmp)
        shutil.copytree(root / "aurora", copy / "aurora")
        shutil.copytree(root / "static", copy / "static")
        path = copy / "data" / "preview" / "layout.json"
        path.parent.mkdir(parents=True)
        damaged = b'{ "units": [null] }\r\n'
        path.write_bytes(damaged)
        sys.path.insert(0, tmp)
        from aurora import server

        assert server.SIMULATE and server.LAYOUT_PATH == path
        assert path.read_bytes() == damaged
        client = TestClient(server.app)

        def respond(route):
            req = route.request
            url = urlsplit(req.url)
            if url.hostname != "aurora.test":
                route.abort()
                return
            if url.path == "/api/layout/unit":
                changes.append(req.post_data_json)
            result = client.request(req.method, url.path, json=req.post_data_json if req.post_data else None)
            route.fulfill(status=result.status_code, body=result.content,
                          content_type=result.headers["content-type"])

        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        page = browser.new_page(reduced_motion="reduce")
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda ws: None)
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=7000)
        notice = page.locator("#layout-warning")
        expect(notice).to_contain_text("read-only default layout")
        first = page.get_by_role("button", name="fan-0 in top-1, 8 LEDs")
        first.press("Enter")
        rotation = page.get_by_role("spinbutton", name="Ring rotation, degrees")
        expect(rotation).to_be_disabled()
        expect(page.get_by_role("combobox", name="Mount slot", exact=True)).to_be_disabled()
        expect(page.get_by_role("checkbox", name="Ring direction flipped")).to_be_disabled()
        expect(page.get_by_role("button", name="Increase ring rotation by 5 degrees")).to_be_disabled()
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(300)
        assert changes == [], changes

        refused = client.post("/api/layout/unit", json={"uid": "fan-0", "rotation_deg": 35})
        assert refused.status_code == 503, refused.text
        assert path.read_bytes() == damaged
        plasma = page.locator('#effects [data-name="plasma"]')
        plasma.press("Enter")
        expect(plasma).to_have_attribute("aria-pressed", "true")
        assert path.read_bytes() == damaged

        # Simulate restoration and a process restart, not auto-repair.
        repaired = server.Layout.default_from_led_ids(server.FALLBACK_LED_IDS)
        repaired.units[0].rotation_deg = 35
        repaired.save(path)
        importlib.reload(server)
        client = TestClient(server.app)
        page.reload()
        page.wait_for_function("!!window.__aurora", timeout=7000)
        expect(notice).to_be_hidden()
        first.press("Enter")
        expect(rotation).to_be_enabled()
        expect(rotation).to_have_value("35")
        page.keyboard.press("ArrowRight")
        expect(rotation).to_have_value("40", timeout=3000)
        assert changes == [{"uid": "fan-0", "rotation_deg": 40}], changes
        assert server.Layout.load(path).units[0].rotation_deg == 40
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
