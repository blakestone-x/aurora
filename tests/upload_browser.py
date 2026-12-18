"""Optional browser smoke test with synthetic uploads and mocked responses.

Install Playwright and run `python -m playwright install chromium`, then
`python -m tests.upload_browser`. To use a different Chromium binary, set
PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH to its absolute path.
"""
import os
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora.server import STATIC, state


def main():
    uploads, choosers = [], []
    errors = []

    def respond(route):
        path = urlsplit(route.request.url).path
        if path == "/api/image":
            uploads.append(route)
            if len(uploads) == 1:
                route.abort()
            elif len(uploads) == 2:
                route.fulfill(status=400, json={"ok": False})
            # Third request held until the test explicitly completes it.
        elif path == "/api/state":
            if len(uploads) == 3:
                route.fulfill(status=503, json={"error": "busy"})
            else:
                route.fulfill(json=state())
        elif path == "/api/presets":
            route.fulfill(json={"presets": []})
        elif path.startswith("/static/"):
            route.fulfill(path=STATIC / path.removeprefix("/static/"))
        elif path == "/":
            route.fulfill(path=STATIC / "index.html")
        else:
            route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        page = browser.new_page(reduced_motion="reduce")
        page.on("pageerror", lambda err: errors.append(err))
        page.on("filechooser", lambda chooser: choosers.append(chooser))
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda ws: None)
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=5000)
        picker = page.locator("#file")
        drop = page.get_by_role("button", name="Upload image or GIF")
        expect(drop).to_have_count(1, timeout=1500)
        fixture = {"name": "test.gif", "mimeType": "image/gif", "buffer": b"mock"}
        drop.focus()
        with page.expect_file_chooser() as keyboard_choice:
            page.keyboard.press("Space")
        keyboard_choice.value.set_files(fixture)
        expect(drop).to_contain_text("could not confirm", timeout=2000)
        expect(picker).to_be_enabled()
        expect(drop).to_be_enabled()
        with page.expect_file_chooser() as mouse_choice:
            drop.click()
        mouse_choice.value.set_files(fixture)
        expect(drop).to_contain_text("could not decode")
        with page.expect_file_chooser() as retry_choice:
            page.keyboard.press("Enter")
        with page.expect_request("**/api/image"):
            retry_choice.value.set_files(fixture)
        expect(picker).to_be_disabled()
        expect(drop).to_be_disabled()
        expect(drop).to_be_focused()
        expect(drop).to_contain_text("uploading")
        page.keyboard.press("Space")  # No second picker while upload is pending.
        drop.evaluate("""el => {
            const dataTransfer = new DataTransfer();
            dataTransfer.items.add(new File(['mock'], 'other.gif'));
            el.dispatchEvent(new DragEvent('drop', {dataTransfer}));
        }""")
        expect(page.locator("#toasts")).to_contain_text("already in progress")
        assert len(uploads) == 3
        assert len(choosers) == 3
        uploads[-1].fulfill(json={"ok": True})
        expect(drop).to_contain_text("image loaded")
        expect(drop).to_contain_text("refresh")
        expect(picker).to_be_enabled()
        expect(drop).to_be_enabled()
        expect(drop).to_be_focused()
        picker.set_input_files(fixture)
        expect(picker).to_be_disabled()
        uploads[-1].fulfill(json={"ok": True})
        expect(drop).to_contain_text("drop or click")
        expect(picker).to_be_enabled()
        assert len(uploads) == 4
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
