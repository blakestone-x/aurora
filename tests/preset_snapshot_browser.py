"""Optional: python -m tests.preset_snapshot_browser with Playwright + Chromium."""
import os
import shutil
from time import monotonic
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora import server


def main():
    client = TestClient(server.app)
    held, saves, applies, readbacks, errors = [], [], [], [], []
    hold = False
    hold_apply = False
    fail_refresh = False
    hold_refresh = False

    def forward(route):
        request = route.request
        url = urlsplit(request.url)
        query = f"?{url.query}" if url.query else ""
        data = request.post_data_json if request.post_data else None
        result = client.request(request.method, url.path + query, json=data)
        route.fulfill(status=result.status_code, body=result.content,
                      content_type=result.headers["content-type"])

    def respond(route):
        url = urlsplit(route.request.url)
        if url.path == "/api/params" and hold:
            held.append(route)
        elif url.path == "/api/state" and hold_refresh:
            readbacks.append(route)
        elif url.path == "/api/state" and fail_refresh:
            route.fulfill(status=503, json={"error": "busy"})
        elif url.path.endswith("/apply"):
            applies.append(route)
            if not hold_apply:
                forward(route)
        elif url.path == "/api/master":
            route.fulfill(status=503, json={"error": "busy"})
        elif url.path == "/api/presets" and route.request.method == "POST":
            saves.append(route.request.post_data_json["name"])
            forward(route)
        elif url.path in ("/", "/api/state", "/api/presets", "/api/params") or url.path.startswith("/static/"):
            forward(route)
        else:
            route.abort()

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        server.SETTINGS_PATH = Path(tmp) / "settings.json"
        server.PRESETS_PATH = Path(tmp) / "presets.json"
        assert server.SIMULATE and client.post("/api/effect/helix").is_success
        engine_before = server.engine.current()["params"]["speed"]
        browser = pw.chromium.launch(executable_path=(os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
                                                       or shutil.which("chromium")),
                                      args=["--no-zygote", "--single-process"])
        page = browser.new_page(reduced_motion="reduce")
        page.on("pageerror", lambda error: errors.append(error))
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda _ws: None)
        def wait_until(condition):
            deadline = monotonic() + 5
            while not condition() and monotonic() < deadline:
                page.wait_for_timeout(50)
            assert condition()

        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora", timeout=15000)
        slider = page.locator("#params").get_by_role("slider", name="Speed", exact=True)
        name_input = page.locator("#preset-name")
        save = page.locator("#preset-save-btn")

        name_input.fill("First speed")
        hold = True
        slider.press("End")
        page.wait_for_timeout(200)
        assert len(held) == 1
        selected_speed = float(slider.input_value())
        assert selected_speed != engine_before
        save.click()
        page.wait_for_timeout(250)
        if saves:
            stale = client.get("/api/presets").json()["presets"][0]["params"]["speed"]
            held.pop().abort()
            raise AssertionError(f"Preset saved speed {stale} before the selected {selected_speed}")

        # A local edit made after Save also cannot sneak into this snapshot.
        slider.press("Home")
        later_speed = float(slider.input_value())
        assert later_speed != selected_speed
        page.wait_for_timeout(150)
        assert len(held) == 1, "later edit overtook the held write"
        hold = False
        forward(held.pop())
        expect(page.locator("#preset-list")).to_contain_text("First speed")
        saved = client.get("/api/presets").json()["presets"]
        assert saved[0]["params"]["speed"] == selected_speed, saved
        end = monotonic() + 2
        while server.engine.current()["params"]["speed"] != later_speed and monotonic() < end:
            page.wait_for_timeout(50)
        assert server.engine.current()["params"]["speed"] == later_speed

        # A failed earlier edit must not silently overwrite a previously saved look.
        name_input.fill("Blocked speed")
        hold = True
        slider.press("End")
        page.wait_for_timeout(200)
        assert len(held) == 1
        save.click()
        held.pop().fulfill(status=503, json={"error": "busy"})
        expect(page.locator("#toasts")).to_contain_text("preset not saved — effect edit not confirmed")
        expect(page.locator("#toasts")).not_to_contain_text("preset saved — Blocked speed")
        assert saves == ["First speed"], saves
        assert [p["name"] for p in client.get("/api/presets").json()["presets"]] == ["First speed"]
        # A later Save click must still not capture old settings while
        # the displayed edit is unconfirmed. Confirm a new edit to recover.
        name_input.fill("After failed edit")
        save.click()
        page.wait_for_timeout(200)
        assert saves == ["First speed"], saves
        hold = False
        with page.expect_response(lambda response: "/api/params?" in response.url) as confirmed:
            slider.press("Home")
        assert confirmed.value.ok
        name_input.fill("Recovered speed")
        save.click()
        expect(page.locator("#preset-list")).to_contain_text("Recovered speed")
        saved = {p["name"]: p["params"]["speed"] for p in client.get("/api/presets").json()["presets"]}
        assert saved == {"First speed": selected_speed, "Recovered speed": later_speed}, saved

        # Applying a same-effect preset must supersede an earlier slider
        # edit, even when the edit is still waiting behind a slow connection.
        apply = page.get_by_role("button", name="Apply preset Recovered speed", exact=True)
        hold = True
        slider.press("End")
        page.wait_for_timeout(200)
        assert len(held) == 1
        apply.focus()
        apply.press("Enter")
        page.wait_for_timeout(250)
        if applies:
            prior_applied = server.engine.current()["params"]["speed"]
            hold = False
            forward(held.pop())
            overwritten = server.engine.current()["params"]["speed"]
            raise AssertionError(f"Apply raced earlier write: {prior_applied} -> {overwritten}")
        hold = False
        forward(held.pop())
        expect(page.locator("#toasts")).to_contain_text("preset applied — Recovered speed")
        assert server.engine.current()["params"]["speed"] == later_speed
        assert float(slider.input_value()) == later_speed
        expect(apply).to_be_focused()

        # A later edit waits for preset readback, and a same-effect readback
        # must not reset that draft or rebuild its focused slider.
        hold_apply = hold_refresh = hold = True
        apply.press("Enter")
        wait_until(lambda: len(applies) == 2)
        slider.press("End")
        page.wait_for_timeout(200)
        assert not held, "new parameter write overtook preset Apply"
        forward(applies[-1])
        wait_until(lambda: len(readbacks) == 1)
        assert not held, "new parameter write overtook preset readback"
        hold_refresh = False
        forward(readbacks.pop())
        wait_until(lambda: len(held) == 1)
        assert server.engine.current()["params"]["speed"] == later_speed
        assert float(slider.input_value()) == selected_speed
        expect(slider).to_be_focused()
        hold = hold_apply = False
        forward(held.pop())

        hold = True
        slider.press("Home")
        page.wait_for_timeout(200)
        assert len(held) == 1
        held.pop().fulfill(status=503, json={"error": "busy"})
        expect(page.locator("#toasts")).to_contain_text("could not confirm effect settings")
        hold = False
        fail_refresh = True
        apply.press("Enter")
        expect(page.locator("#toasts")).to_contain_text("preset accepted — refresh to update controls")
        expect(page.locator("#toasts")).not_to_contain_text("preset applied — Recovered speed")
        assert server.engine.current()["params"]["speed"] == later_speed
        fail_refresh = False
        name_input.fill("After accepted but unrefreshed")
        save.click()
        expect(page.locator("#toasts")).to_contain_text("preset not saved — effect edit not confirmed")
        assert saves == ["First speed", "Recovered speed"], saves

        apply.press("Enter")
        expect(page.locator("#toasts")).to_contain_text("preset applied — Recovered speed")
        name_input.fill("After confirmed apply")
        save.click()
        expect(page.locator("#preset-list")).to_contain_text("After confirmed apply")
        confirmed = next(p for p in client.get("/api/presets").json()["presets"]
                         if p["name"] == "After confirmed apply")
        assert confirmed["params"]["speed"] == later_speed

        # A failed master flush never calls the save closure. It still
        # must not free a later parameter write to overtake an earlier one.
        name_input.fill("Failed master")
        hold = True
        slider.press("End")
        page.wait_for_timeout(200)
        assert len(held) == 1
        page.get_by_role("slider", name="Master brightness").press("Home")
        save.click()
        expect(page.locator("#toasts")).to_contain_text("preset not saved — retry Save")
        slider.press("Home")
        page.wait_for_timeout(200)
        assert len(held) == 1, "failed master flush released a later slider edit too early"
        hold = False
        forward(held.pop())
        end = monotonic() + 2
        while server.engine.current()["params"]["speed"] != later_speed and monotonic() < end:
            page.wait_for_timeout(50)
        assert server.engine.current()["params"]["speed"] == later_speed
        assert saves == ["First speed", "Recovered speed", "After confirmed apply"], saves
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
