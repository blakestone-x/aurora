"""Optional: python -m tests.effect_persistence_browser with cached Chromium."""
import json
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora import server


def main():
    assert server.SIMULATE
    errors = []
    failure = None
    client = TestClient(server.app, raise_server_exceptions=False)

    def respond(route):
        path = urlsplit(route.request.url).path
        if path == "/api/state" and failure == "refresh":
            route.fulfill(status=503, json={"error": "busy"})
        elif path == "/api/presets":
            route.fulfill(json={"presets": []})
        elif path.startswith(("/api/effect/", "/api/identify/", "/static/")) or path in (
            "/", "/api/state", "/api/layout/unit",
        ):
            request = route.request
            data = request.post_data_json if request.post_data else None
            result = client.request(request.method, path, json=data)
            route.fulfill(status=result.status_code, body=result.content,
                          content_type=result.headers["content-type"])
        else:
            route.abort()

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.SETTINGS_PATH = Path(tmp) / "settings.json"
        server.LAYOUT_PATH = Path(tmp) / "layout.json"
        assert client.post("/api/effect/off").is_success
        browser = pw.chromium.launch(executable_path=(
            os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH") or shutil.which("chromium")
        ))
        page = browser.new_page(reduced_motion="reduce")
        page.on("pageerror", lambda err: errors.append(err))
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda ws: None)
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=5000)
        toasts = page.locator("#toasts")
        effects = page.locator("#effects")
        pressed = effects.get_by_role("button", pressed=True)
        expect(pressed).to_have_attribute("data-name", "off")
        plasma = effects.locator('[data-name="plasma"]')
        # Inject a real local storage failure before the atomic replacement.
        # Do not send frames/metadata: the UI must learn this through REST.
        original = server.SETTINGS_PATH.read_bytes()
        block_save = server.SETTINGS_PATH.with_suffix(".tmp")
        block_save.mkdir()
        helix = effects.locator('[data-name="helix"]')
        with page.expect_response("**/api/effect/helix") as attempted:
            helix.press("Enter")
        assert attempted.value.status == 500
        assert server.engine.current()["effect"] == "helix"
        assert server.SETTINGS_PATH.read_bytes() == original
        expect(pressed).to_have_attribute("data-name", "helix", timeout=2000)
        assert attempted.value.json()["applied"] is True
        assert attempted.value.json()["ok"] is False
        expect(helix).to_be_focused()
        expect(toasts).to_contain_text("could not save settings for restart")

        failure = "refresh"
        plasma.press("Enter")
        expect(toasts).to_contain_text("Refresh to update controls")
        expect(toasts).to_contain_text("could not save settings for restart")
        assert server.engine.current()["effect"] == "plasma"
        assert server.SETTINGS_PATH.read_bytes() == original
        expect(pressed).to_have_attribute("data-name", "helix")

        # Once storage is repaired, explicitly selecting the same effect
        # saves that current effect without changing to a different program.
        block_save.rmdir()
        live_settings = server.engine.current()
        failure = None
        with page.expect_response("**/api/effect/plasma") as saved:
            plasma.press("Enter")
        assert saved.value.ok and saved.value.json() == {"ok": True}
        assert server.engine.current() == live_settings
        expect(pressed).to_have_attribute("data-name", "plasma")
        assert json.loads(server.SETTINGS_PATH.read_text())["effect"] == "plasma"
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
