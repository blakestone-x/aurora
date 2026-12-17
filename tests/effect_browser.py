"""Optional: python -m tests.effect_browser with Playwright and Chromium.

Use a temporary simulator settings file and the real FastAPI effect routes.
"""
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
    errors, sockets = [], []
    failure = None
    client = TestClient(server.app)

    def respond(route):
        path = urlsplit(route.request.url).path
        if path.startswith("/api/effect/") and failure == "post":
            route.abort()
        elif path == "/api/state" and failure == "refresh":
            route.fulfill(status=503, json={"error": "busy"})
        elif path == "/api/presets":
            route.fulfill(json={"presets": []})
        elif path.startswith(("/api/effect/", "/static/")) or path in ("/", "/api/state"):
            result = client.request(route.request.method, path)
            route.fulfill(status=result.status_code, body=result.content,
                          content_type=result.headers["content-type"])
        else:
            route.abort()

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.SETTINGS_PATH = Path(tmp) / "settings.json"
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(reduced_motion="reduce")
        page.on("pageerror", lambda err: errors.append(err))
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda ws: sockets.append(ws))
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=5000)
        toasts = page.locator("#toasts")
        effects = page.locator("#effects")
        pressed = effects.get_by_role("button", pressed=True)
        off = effects.locator('[data-name="off"]')
        off.focus()
        page.keyboard.press("Space")
        expect(toasts).to_contain_text("preview off", timeout=2000)
        expect(toasts).not_to_contain_text("returned to iCUE")
        assert server.engine.current()["effect"] == "off"
        selection = (off.evaluate("el => el === document.activeElement"),
                     pressed.evaluate_all("els => els.map(el => el.dataset.name)"))
        assert selection == (True, ["off"]), selection

        failure = "post"
        plasma = page.locator('#effects [data-name="plasma"]')
        plasma.click()
        expect(toasts).to_contain_text("could not confirm effect change")
        assert server.engine.current()["effect"] == "off"

        failure = "refresh"
        plasma.click()
        expect(toasts).to_contain_text("effect accepted")
        assert server.engine.current()["effect"] == "plasma"

        failure = None
        plasma.click()
        expect(effects.locator(".active")).to_have_attribute("data-name", "plasma")
        expect(pressed).to_have_attribute("data-name", "plasma")
        expect(plasma).to_be_focused()

        # Simulate a second controller's effect change without any hardware.
        # Streaming selection updates must not move the first user's focus.
        assert client.post("/api/effect/helix").is_success
        assert len(sockets) == 1
        sockets[0].send(server.engine.meta_json())
        expect(effects.locator(".active")).to_have_attribute("data-name", "helix")
        expect(pressed).to_have_attribute("data-name", "helix")
        expect(plasma).to_be_focused()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
