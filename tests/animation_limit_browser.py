"""Offline animation upload through Chromium and Aurora's real multipart API."""
import os
import shutil
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from PIL import Image
from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora import server


def fixture(frame_count):
    frames = [Image.new("RGB", (2, 2), ("red", "lime", "blue")[i % 3])
              for i in range(frame_count)]
    buf = BytesIO()
    frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:],
                   duration=80, loop=0)
    with Image.open(buf) as gif:
        assert gif.n_frames == frame_count
    return {"name": f"animation-{frame_count}.gif", "mimeType": "image/gif",
            "buffer": buf.getvalue()}


def main():
    client = TestClient(server.app)
    errors, uploads = [], []

    def respond(route):
        request = route.request
        path = urlsplit(request.url).path
        if path == "/api/image":
            response = client.post(path, content=request.post_data_buffer,
                                   headers={"content-type": request.headers["content-type"]})
            uploads.append((response.status_code, response.json()))
        elif path in ("/", "/api/state", "/api/presets") or path.startswith("/static/"):
            response = client.get(path)
        else:
            return route.abort()
        route.fulfill(status=response.status_code, body=response.content,
                      content_type=response.headers["content-type"])

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.SETTINGS_PATH = Path(tmp) / "settings.json"
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
                                     or shutil.which("chromium"))
        page = browser.new_page(reduced_motion="reduce")
        page.on("pageerror", lambda err: errors.append(err))
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda ws: None)
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=5000)
        drop = page.get_by_role("button", name="Upload image or GIF")
        picker = page.locator("#file")
        pressed = page.locator("#effects").get_by_role("button", pressed=True)

        picker.set_input_files(fixture(240))
        expect(page.locator("#toasts")).to_contain_text("image loaded — animation-240.gif")
        expect(pressed).to_have_attribute("data-name", "image")
        accepted_panel = server.engine._effect
        accepted_settings = server.SETTINGS_PATH.read_bytes()
        assert len(accepted_panel.frames) == 240
        assert accepted_panel.frames[-1][0, 0].tolist() == [0, 0, 255]

        picker.set_input_files(fixture(241))
        expect(picker).to_be_enabled()
        assert uploads == [(200, {"ok": True}), (400, {"ok": False, "error": "frame_limit", "limit": 240})], uploads
        expect(drop).to_contain_text("too many frames (max 240)")
        expect(pressed).to_have_attribute("data-name", "image")
        assert server.engine._effect is accepted_panel
        assert server.SETTINGS_PATH.read_bytes() == accepted_settings
        assert not errors, errors
        browser.close()
    print("240 frames accepted; 241 rejected in the picker without replacing playback or settings.")


if __name__ == "__main__":
    main()
