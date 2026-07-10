"""Aurora web server: UI, REST control surface, WebSocket preview stream."""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import uvicorn
from fastapi import FastAPI, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .bridge import Bridge
from .engine import Engine
from .effects import catalog
from .layout import Layout, SLOTS

log = logging.getLogger("aurora.server")

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
LAYOUT_PATH = ROOT / "data" / "layout.json"

# 92-LED reference layout (9 RX fans + TITAN pump) in the hub's REAL
# daisy-chain port order, captured from live enumeration (tools/probe_icue.py).
# Used when hardware is unreachable (RDP session, no iCUE, other machine);
# the engine rebinds to live ids within seconds of the bridge connecting.
_FAN_BLOCK_STARTS = [0xC0021, 0xC0029, 0xC0019, 0xC0011, 0xC0001,
                     0xC0041, 0xC0031, 0xC0009, 0xC0039]
FALLBACK_LED_IDS = [0xB0001 + i for i in range(20)] + \
                   [s + i for s in _FAN_BLOCK_STARTS for i in range(8)]

bridge = Bridge()

if LAYOUT_PATH.exists():
    try:
        layout = Layout.load(LAYOUT_PATH)
    except Exception:
        log.warning("layout.json unreadable - rebuilding defaults")
        layout = Layout.default_from_led_ids(FALLBACK_LED_IDS)
        layout.save(LAYOUT_PATH)
else:
    layout = Layout.default_from_led_ids(FALLBACK_LED_IDS)
    layout.save(LAYOUT_PATH)

engine = Engine(bridge, layout)
engine.layout_save_cb = lambda: layout.save(LAYOUT_PATH)
app = FastAPI(title="Aurora")


@app.on_event("startup")
async def _startup():
    engine.attach_loop(asyncio.get_running_loop())
    bridge.start()
    engine.start()


@app.on_event("shutdown")
async def _shutdown():
    engine.stop()
    bridge.stop()


# -- REST -------------------------------------------------------------------
@app.get("/api/state")
def state():
    return {
        "bridge": bridge.status,
        "engine": engine.current(),
        "effects": catalog(),
        "layout": layout.to_dict(),
    }


@app.post("/api/effect/{name}")
async def set_effect(name: str, params: dict | None = None):
    ok = engine.set_effect(name, params)
    return JSONResponse({"ok": ok}, status_code=200 if ok else 404)


@app.post("/api/params")
async def set_params(params: dict):
    engine.set_params(params)
    return {"ok": True}


@app.post("/api/layout/unit")
async def patch_unit(patch: dict):
    ok = layout.apply_patch(patch)
    if ok:
        layout.save(LAYOUT_PATH)
        engine.refresh_layout()
    return JSONResponse({"ok": ok}, status_code=200 if ok else 404)


@app.post("/api/identify/{uid}")
async def identify(uid: str):
    engine.identify(uid)
    return {"ok": True}


@app.post("/api/sweep")
async def sweep(body: dict | None = None):
    engine.sweep((body or {}).get("per_unit", 3.0))
    return {"ok": True}


@app.post("/api/image")
async def upload_image(file: UploadFile):
    data = await file.read()
    ok = engine.load_image(data)
    return JSONResponse({"ok": ok}, status_code=200 if ok else 400)


# -- WebSocket preview --------------------------------------------------------
@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=2)
    engine.subscribe(queue)
    try:
        while True:
            msg = await queue.get()
            await sock.send_text(json.dumps({"type": "frame", **msg}))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        engine.unsubscribe(queue)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")


def main():
    import os
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    # AURORA_HOST=<tailscale/LAN ip> lets other devices drive the wall while
    # this box sits console-attached. Default stays loopback-only.
    host = os.environ.get("AURORA_HOST", "127.0.0.1")
    port = int(os.environ.get("AURORA_PORT", "8321"))
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
