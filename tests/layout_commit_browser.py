"""Optional: python -m tests.layout_commit_browser with cached Chromium."""

import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright


def main():
    os.environ["AURORA_SIMULATE"] = "1"
    root = Path(__file__).resolve().parents[1]
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        scratch = Path(tmp)
        for subdir in ("static", "aurora"):
            shutil.copytree(root / subdir, scratch / subdir)
        sys.path.insert(0, tmp)
        from aurora import server

        path = server.LAYOUT_PATH
        assert server.SIMULATE and path.is_relative_to(scratch)
        client = TestClient(server.app, raise_server_exceptions=False)
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        replaces = Path.replace
        for width in (390, 1440):
            server.layout = server.Layout.default_from_led_ids(server.FALLBACK_LED_IDS)
            server.engine = server.Engine(server.bridge, server.layout)
            server.layout.save(path)
            original = path.read_bytes()
            statuses, errors = [], []
            fault = True

            def refuse_replace(source, target):
                if fault and target == path:
                    raise OSError("synthetic disk refusal")
                return replaces(source, target)

            def respond(route):
                request = route.request
                url = urlsplit(request.url)
                if url.hostname != "aurora.test":
                    route.abort()
                    return
                result = client.request(request.method, url.path,
                                        json=request.post_data_json if request.post_data else None)
                if url.path == "/api/layout/unit":
                    statuses.append(result.status_code)
                route.fulfill(status=result.status_code, body=result.content,
                              content_type=result.headers.get("content-type"))

            page = browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/*", respond)
            page.route_web_socket("**/ws", lambda ws: None)
            page.goto("http://aurora.test/")
            page.wait_for_function("!!window.__aurora", timeout=7000)
            page.get_by_role("button", name="fan-0 in top-1, 8 LEDs").press("Enter")
            mount = page.get_by_label("Mount slot", exact=True)
            old_center = page.evaluate("window.__aurora.getEntry('fan-0').center.toArray()")
            notice = page.locator("#toasts .toast:not(.out)")
            with patch.object(Path, "replace", refuse_replace):
                mount.select_option("top-2")
                expect(notice).to_contain_text("could not confirm layout change")
                expect(mount).to_have_value("top-1")
                expect(page.get_by_role("button", name="fan-1 in top-2, 8 LEDs")).to_be_visible()
                assert page.evaluate("window.__aurora.getEntry('fan-0').center.toArray()") == old_center
                assert statuses == [503] and path.read_bytes() == original
                fault = False
                mount.select_option("top-2")
                expect(notice).to_have_text("layout saved")
                expect(mount).to_have_value("top-2")
                expect(page.get_by_role("button", name="fan-1 in top-1, 8 LEDs")).to_be_visible()
                assert page.evaluate("window.__aurora.getEntry('fan-0').center.toArray()") != old_center
                assert statuses == [503, 200] and path.read_bytes() != original
            assert not errors, errors
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
