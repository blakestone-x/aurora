"""Optional offline shared-state simulator regression, using cached Chromium."""
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright


HOOK = """
(() => {
  const actual = window.fetch.bind(window);
  window.fixture = { hold: null, caught: null, release: null, returned: 0 };
  window.fetch = async (input, options) => {
    const url = new URL(input, location.href);
    const type = url.pathname === '/api/state' ? 'get'
               : url.pathname === '/api/layout/unit' ? 'post' : '';
    const f = window.fixture;
    const gate = f.hold;
    if (gate?.type !== type) return actual(input, options);
    f.hold = null;
    const wait = async () => {
      f.caught = gate;
      await new Promise(resolve => { f.release = resolve; });
    };
    if (gate.before) await wait();
    const response = await actual(input, options);
    if (!gate.before) await wait();
    ++f.returned;
    return response;
  };
})();
"""


def main():
    os.environ["AURORA_SIMULATE"] = "1"
    source = Path(__file__).resolve().parents[1]
    with TemporaryDirectory() as td, sync_playwright() as pw:
        scratch = Path(td)
        for name in ("static", "aurora"):
            shutil.copytree(source / name, scratch / name)
        sys.path.insert(0, td)
        from aurora import server

        assert server.SIMULATE and server.LAYOUT_PATH.is_relative_to(scratch)
        client = TestClient(server.app, raise_server_exceptions=False)

        browser = pw.chromium.launch(
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"),
            args=["--no-sandbox", "--disable-dev-shm-usage", "--use-gl=angle",
                  "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
        )
        page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page.set_default_timeout(15000)
        edits, errors, outbound = [], [], []

        def respond(route):
            req = route.request
            url = urlsplit(req.url)
            if url.hostname != "aurora.test":
                outbound.append(url.hostname)
                route.abort()
                return
            payload = req.post_data_json if req.post_data else None
            result = client.request(req.method, url.path, json=payload)
            if url.path == "/api/layout/unit":
                edits.append((payload, result.status_code))
            route.fulfill(status=result.status_code, body=result.content,
                          content_type=result.headers.get("content-type"))

        page.route("**/*", respond)
        page.route_web_socket("**/ws", lambda _: None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script(HOOK)
        page.goto("http://aurora.test/")
        page.wait_for_function("!!window.__aurora && !document.querySelector('#shell').inert")

        def nudge(uid):
            page.evaluate("""uid => {
                const button = document.querySelector('.tree-row[data-uid="' + uid + '"]');
                button.focus(); button.click();
                document.querySelector('#u-rot-plus').click();
            }""", uid)

        def hold(kind, before):
            page.evaluate("""gate => {
                window.fixture.hold = gate;
                window.fixture.caught = null;
                window.fixture.release = null;
            }""", {"type": kind, "before": before})

        def caught():
            page.wait_for_function("!!window.fixture.release")

        def release():
            page.evaluate("window.fixture.release()")

        def rotations(a, b, revision=None):
            expression = """([a, b, rev]) => {
                const state = window.__aurora.state();
                const [first, second] = state.layout.units;
                return first.rotation_deg === a && second.rotation_deg === b
                    && (rev === null || state.layout_receipt.revision === rev);
            }"""
            try:
                page.wait_for_function(expression, arg=[a, b, revision], polling=75)
            except Exception:
                raise AssertionError((a, b, revision, edits, page.evaluate("""() => {
                    const s = window.__aurora.state();
                    return [s.layout.units.slice(0,2).map(u => u.rotation_deg), s.layout_receipt,
                            window.fixture.caught, window.fixture.returned];
                }"""))) from None

        # Wait for the specific browser action to settle, including a same-text
        # coalesced toast. This does not use timeout delays to order responses.
        page.evaluate("""() => {
            window.layoutReceipts = 0;
            new MutationObserver(mutations => {
                if (mutations.some(m => [...m.addedNodes].some(n => n.textContent.startsWith('layout saved')))) {
                    ++window.layoutReceipts;
                }
            }).observe(document.querySelector('#toasts'), { childList:true, subtree:true });
        }""")

        def release_saved():
            prior = page.evaluate("window.layoutReceipts")
            release()
            page.wait_for_function("prior => window.layoutReceipts > prior", arg=prior)

        hold("get", False)
        nudge("fan-0")
        caught()  # first genuine GET snapshot captured with only one commit
        page.locator('#effects [data-name="plasma"]').click()
        page.wait_for_function("window.__aurora.state().engine.effect === 'plasma'", polling=75)
        nudge("fan-1")
        rotations(5, 5, 2)
        release_saved()
        rotations(5, 5, 2)  # parent visibly becomes 5/0 here
        assert page.evaluate("window.__aurora.state().engine.effect") == 'plasma'
        print("Reverse response and control preservation passed")

        hold("get", True)
        nudge("fan-0")
        caught()  # first browser GET has started, but hasn't reached the server
        nudge("fan-1")
        rotations(10, 10, 4)
        assert client.post("/api/layout/unit", json={"uid":"fan-1","rotation_deg":15}).is_success
        release_saved()
        rotations(10, 15, 5)  # later arrival, newer authoritative server revision
        print("Reverse GET arrival passed")

        hold("post", True)
        nudge("fan-0")
        caught()
        nudge("fan-1")
        rotations(10, 20, 6)  # previous confirmed angle until the deferred POST runs
        release_saved()
        rotations(15, 20, 7)
        assert edits[-2:] == [({"uid":"fan-1","rotation_deg":20}, 200),
                              ({"uid":"fan-0","rotation_deg":15}, 200)]
        print("Reverse intent/commit order passed")

        # No second layout edit: both snapshots carry revision 8, but the
        # effect readback already confirmed Helix when the old Plasma GET lands.
        hold("get", False)
        nudge("fan-2")
        caught()
        helix = page.locator('#effects [data-name="helix"]')
        helix.click()
        page.wait_for_function("window.__aurora.state().engine.effect === 'helix'")
        rotations(15, 20, 8)
        release_saved()
        assert page.evaluate("window.__aurora.state().engine.effect") == "helix"
        assert helix.get_attribute("aria-pressed") == "true"
        print("Same-revision effect preservation passed")

        hold("get", False)
        nudge("fan-0")
        caught()  # withhold previous-process snapshot that contains the new 20-degree draft
        old_epoch = server.engine.layout_readback()[1]["epoch"]
        server.engine = server.Engine(server.bridge, server.Layout.load(server.LAYOUT_PATH))
        assert server.engine.layout_readback()[1]["epoch"] != old_epoch

        # Hold a queued rotation on the operator side, then use the ordinary
        # effect-readback path to discover the restarted service.
        page.evaluate("""() => {
            const timer = window.setTimeout;
            window.setTimeout = (fn, ms, ...args) => {
                if (ms !== 180) return timer(fn, ms, ...args);
                window.queuedCallback = fn;
                return timer(fn, 30000, ...args);
            };
        }""")
        before_restart = len(edits)
        nudge("fan-1")
        page.locator('#effects [data-name="comet"]').click()
        page.wait_for_function("document.querySelector('#layout-warning').textContent.includes('Aurora restarted') && !document.querySelector('#layout-warning').hidden")
        assert page.evaluate("window.__aurora.state().engine.effect") == 'comet'
        assert page.evaluate("window.__aurora.state().layout_receipt.epoch") == old_epoch
        assert page.evaluate("document.querySelector('#u-rot-plus').disabled")
        rotations(15, 20)
        page.evaluate("window.queuedCallback()")
        release_saved()
        rotations(15, 20)
        assert not page.locator("#layout-warning").is_hidden()
        assert page.evaluate("document.querySelector('#u-rot-plus').disabled")
        assert len(edits) == before_restart
        assert [u.rotation_deg for u in server.Layout.load(server.LAYOUT_PATH).units[:2]] == [20, 20]
        page.reload()
        page.wait_for_function("!!window.__aurora && !document.querySelector('#shell').inert")
        rotations(20, 20)
        assert page.locator("#layout-warning").is_hidden()
        assert not errors and not outbound, (errors, outbound)
        print("Confirmed reverse responses, reverse GET arrival, real commit order, and restart boundary")
        browser.close()


if __name__ == "__main__":
    main()
