"""Optional Chromium regression for deliberate preset deletion in the simulator."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora import server


def main():
    deletes, errors = [], []
    client = TestClient(server.app)

    def respond(route):
        path = urlsplit(route.request.url).path
        method = route.request.method
        if method == "DELETE":
            deletes.append(path)
        if path.startswith(("/api/presets", "/static/")) or path in ("/", "/api/state"):
            result = client.request(method, path)
            route.fulfill(status=result.status_code, body=result.content,
                          content_type=result.headers["content-type"])
        else:
            route.abort()

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.PRESETS_PATH = Path(tmp) / "presets.json"
        for name in ("North", "South"):
            assert client.post("/api/presets", json={"name": name}).is_success
        original = server.PRESETS_PATH.read_bytes()
        browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"))
        page = browser.new_page(reduced_motion="reduce")
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda ws: None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=5000)

        delete = page.get_by_role("button", name="Delete preset North", exact=False)
        confirm = page.get_by_role("button", name="Confirm deletion of preset North")
        delete.focus()
        page.keyboard.down("Enter")
        page.keyboard.down("Enter")  # A held key repeats before its first release.
        page.keyboard.up("Enter")
        try:
            expect(confirm).to_be_focused(timeout=1500)
        except AssertionError as error:
            raise AssertionError(f"Delete requests after one held Enter: {deletes}") from error
        assert not deletes, deletes
        assert server.PRESETS_PATH.read_bytes() == original

        page.wait_for_timeout(2300)  # Outlast the old two-second confirmation.
        expect(confirm).to_be_focused()
        page.keyboard.press("Escape")
        expect(delete).to_be_focused()
        expect(confirm).to_have_count(0)

        page.keyboard.press("Enter")
        expect(confirm).to_be_focused()
        page.get_by_role("button", name="Apply preset South").focus()
        expect(confirm).to_have_count(0)
        assert not deletes, deletes

        delete.focus()
        page.keyboard.press("Enter")
        expect(confirm).to_be_focused()
        with page.expect_response("**/api/presets/North") as deletion:
            page.keyboard.press("Enter")
        assert deletion.value.ok
        expect(page.get_by_role("button", name="Apply preset North")).to_have_count(0)
        assert deletes == ["/api/presets/North"], deletes
        presets = client.get("/api/presets").json()["presets"]
        assert [p["name"] for p in presets] == ["South"], presets
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
