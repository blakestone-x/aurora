"""Optional: python -m tests.show_mode_browser with Playwright and Chromium.

Use preview data and intercept all requests. No running server or SDK required.
"""
import os
import shutil
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

os.environ["AURORA_SIMULATE"] = "1"
from aurora.server import STATIC, state


def main():
    posts = []

    def respond(route):
        path = urlsplit(route.request.url).path
        if route.request.method == "POST":
            posts.append(path)
            route.fulfill(json={"ok": True})
        elif path == "/api/state":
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
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(reduced_motion="reduce")
        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda ws: None)
        page.on("pageerror", lambda err: print(err))
        page.goto("http://aurora.test/?show=1")
        page.wait_for_function("!!window.__aurora", timeout=5000)

        def pick_unit():
            # Find a real pickable mesh in the current camera projection.
            point = page.evaluate("""() => {
              const {width, height} = document.querySelector('#scene').getBoundingClientRect();
              for (let y = 100; y < height - 40; y += 15)
                for (let x = 0; x < width - 75; x += 15) {
                  const uid = window.__aurora.pickAt(x, y);
                  if (uid && !window.__aurora.vp.cubePick(x, y)) return {x, y, uid};
                }
            }""")
            assert point
            return point

        def click_unit():
            point = pick_unit()
            uid = point.pop("uid")
            page.locator("#scene").click(position=point)
            return uid

        click_unit()
        page.locator("#bridge-canvas").click(position={"x": 30, "y": 12})
        assert page.locator("#readout").evaluate("r => r.hidden"), posts
        assert posts == [], posts
        page.keyboard.press("Escape")

        # A held F sends repeated keydowns. It must not silently re-enable
        # Identify while the operator is using the wallboard.
        page.keyboard.down("f")
        page.keyboard.down("f")
        page.keyboard.up("f")
        assert page.locator("#shell").evaluate("s => s.classList.contains('show-mode')")
        page.locator("#bridge-canvas").click(position={"x": 30, "y": 12})
        assert posts == [], posts
        page.keyboard.press("f")
        assert not page.locator("#shell").evaluate("s => s.classList.contains('show-mode')")

        # Beginning an orbit directly over a fan must not select or identify
        # it. Return to the down point before release to catch click tests
        # that look at only the endpoints rather than the whole gesture.
        point = pick_unit()
        canvas = page.locator("#scene").bounding_box()
        x, y = canvas["x"] + point["x"], canvas["y"] + point["y"]
        before = page.evaluate("window.__aurora.vp.camera.position.toArray()")
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 70, y + 20, steps=5)
        page.wait_for_function("""before => window.__aurora.vp.camera.position
            .toArray().some((v, i) => Math.abs(v - before[i]) > 1)""", arg=before)
        page.mouse.move(x, y, steps=5)
        page.mouse.up()
        assert page.locator("#readout").evaluate("r => r.hidden"), posts
        assert posts == [], posts

        uid = click_unit()
        page.wait_for_function("!document.querySelector('#readout').hidden", timeout=3000)
        assert posts == ["/api/identify/" + uid], posts
        browser.close()


if __name__ == "__main__":
    main()
