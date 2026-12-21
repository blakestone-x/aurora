"""Aurora web server: UI, REST control surface, WebSocket preview stream."""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .bridge import Bridge, SIMULATE
from .engine import Engine
from .effects import ImageFrameLimitError, catalog
from .layout import InvalidRotation, Layout, SLOTS, SlotConflict
from .presets import PresetReadError, preset_name, read_presets

log = logging.getLogger("aurora.server")

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
DATA = ROOT / "data" / "preview" if SIMULATE else ROOT / "data"
LAYOUT_PATH = DATA / "layout.json"
SETTINGS_PATH = DATA / "settings.json"
PRESETS_PATH = DATA / "presets.json"

# 92-LED reference layout (9 RX fans + TITAN pump) in the hub's REAL
# daisy-chain port order, captured from live enumeration (tools/probe_icue.py).
# Used when hardware is unreachable (RDP session, no iCUE, other machine);
# the engine rebinds to live ids within seconds of the bridge connecting.
_FAN_BLOCK_STARTS = [0xC0021, 0xC0029, 0xC0019, 0xC0011, 0xC0001,
                     0xC0041, 0xC0031, 0xC0009, 0xC0039]
FALLBACK_LED_IDS = [0xB0001 + i for i in range(20)] + \
                   [s + i for s in _FAN_BLOCK_STARTS for i in range(8)]

def _load_startup_layout(path: Path) -> tuple[Layout, bool]:
    try:
        return Layout.load(path), True
    except FileNotFoundError:
        # A new install can save defaults; a dangling link is not a new install.
        if not path.is_symlink():
            defaults = Layout.default_from_led_ids(FALLBACK_LED_IDS)
            defaults.save(path)
            return defaults, True
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        pass
    if not SIMULATE:
        raise RuntimeError(
            "Cannot load layout.json. Restore a valid layout and restart hardware mode. "
            "For an isolated preview, start with AURORA_SIMULATE=1."
        )
    log.warning("layout.json unreadable - preserving it and using a read-only preview layout")
    return Layout.default_from_led_ids(FALLBACK_LED_IDS), False


layout, layout_editable = _load_startup_layout(LAYOUT_PATH)
bridge = Bridge()
engine = Engine(bridge, layout)
if layout_editable:
    engine.layout_save_cb = lambda: layout.save(LAYOUT_PATH)


# -- persistence helpers -------------------------------------------------------
def _atomic_write_json(path: Path, obj) -> None:
    """Atomic JSON write — same crash-safety contract as Layout.save."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=2))
    tmp.replace(path)


def _read_json(path: Path, fallback):
    if not path.exists():
        return fallback
    try:
        return json.loads(path.read_text())
    except Exception:
        log.warning("%s unreadable - ignoring", path.name)
        return fallback


def _save_settings() -> None:
    settings = engine.current()
    settings["master"] = engine.master
    if settings["effect"] != "image":
        settings["image_params"] = engine.image_params()
    _atomic_write_json(SETTINGS_PATH, settings)


def _restore_settings() -> None:
    s = _read_json(SETTINGS_PATH, None)
    if not isinstance(s, dict):
        return
    # Restore sections independently so one malformed field can't prevent
    # startup or discard a valid selection (especially Off).
    master = s.get("master")
    if isinstance(master, dict):
        engine.set_master(master.get("brightness"), master.get("gamma"))
    effect = str(s.get("effect") or "")
    params = s.get("params")
    if not isinstance(params, dict):
        params = None
    if effect == "image":
        # image frames are never persisted: restoring "image" would seize
        # exclusive control and push solid black until someone intervenes
        if params is not None:
            engine.restore_image_params(params)
        effect, params = "wavefront", None
    elif isinstance(s.get("image_params"), dict):
        engine.restore_image_params(s["image_params"])
    if effect:
        engine.set_effect(effect, params, fade=False)
    log.info("restored settings: effect=%s master=%s", effect, engine.master)


_restore_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    engine.attach_loop(asyncio.get_running_loop())
    bridge.start()
    engine.start()
    yield
    engine.stop()
    bridge.stop()


app = FastAPI(title="Aurora", lifespan=lifespan)


# -- REST -------------------------------------------------------------------
@app.get("/api/state")
def state():
    current_layout, layout_receipt = engine.layout_readback()
    return {
        "bridge": bridge.status,
        "engine": engine.current(),
        "master": engine.master,
        "effects": catalog(),
        "layout": current_layout,
        "layout_receipt": layout_receipt,
        "layout_editable": layout_editable,
        "telemetry": engine.telemetry(),
    }


def _effect_error(name: str):
    if name == "image":
        return JSONResponse({"ok": False, "error": "Upload an image or GIF first."},
                            status_code=409)
    return JSONResponse({"ok": False, "error": "unknown effect"}, status_code=404)


@app.post("/api/effect/{name}")
async def set_effect(name: str, params: dict | None = None):
    if not engine.set_effect(name, params):
        return _effect_error(name)
    try:
        _save_settings()
    except OSError as exc:
        log.warning("Effect applied but settings could not be saved: %s", exc)
        return JSONResponse({
            "ok": False,
            "applied": True,
            "error": "Effect changed, but Aurora could not save settings for restart.",
        }, status_code=500)
    return {"ok": True}


@app.post("/api/params")
async def set_params(params: dict, effect: str | None = None):
    if not engine.set_params(params, expected_effect=effect):
        return JSONResponse({"ok": False, "error": "Active effect changed."},
                            status_code=409)
    _save_settings()
    return {"ok": True}


@app.post("/api/master")
async def set_master(body: dict):
    master = engine.set_master(body.get("brightness"), body.get("gamma"))
    _save_settings()
    return {"ok": True, "master": master}


@app.post("/api/layout/unit")
def patch_unit(patch: dict):
    if not layout_editable:
        return JSONResponse({
            "ok": False,
            "error": "Saved layout unavailable. Restore layout.json and restart to edit.",
        }, status_code=503)
    try:
        ok = engine.commit_layout_patch(patch, lambda candidate: candidate.save(LAYOUT_PATH))
    except InvalidRotation as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    except SlotConflict as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=409)
    except OSError:
        log.warning("operator layout save failed; the previous layout remains active")
        return JSONResponse({"ok": False, "error": "Layout could not be saved; previous layout remains active."},
                            status_code=503)
    return JSONResponse({"ok": ok}, status_code=200 if ok else 404)


@app.post("/api/identify/{uid}")
async def identify(uid: str):
    if not engine.identify(uid):
        return JSONResponse({"ok": False, "error": "unknown unit"}, status_code=404)
    return {"ok": True}


@app.post("/api/sweep")
async def sweep(body: dict | None = None):
    engine.sweep((body or {}).get("per_unit", 3.0))
    return {"ok": True}


@app.post("/api/calibration/stop")
async def stop_calibration():
    engine.stop_calibration()
    return {"ok": True}


@app.post("/api/image")
async def upload_image(file: UploadFile):
    data = await file.read()
    try:
        ok = engine.load_image(data)
    except ImageFrameLimitError as e:
        return JSONResponse({"ok": False, "error": "frame_limit", "limit": e.limit}, status_code=400)
    if ok:
        _save_settings()
    return JSONResponse({"ok": ok}, status_code=200 if ok else 400)


# -- presets ------------------------------------------------------------------
@app.exception_handler(PresetReadError)
async def preset_read_error(request, exc):
    log.warning("Unable to load %s; leaving presets untouched", PRESETS_PATH)
    return JSONResponse({
        "ok": False,
        "error": "Can't read presets.json. Check file access or restore a backup, then retry the preset list.",
    }, status_code=503)


def _preset_payload(name: str, data: dict) -> dict:
    return {"name": name, **data}


@app.get("/api/presets")
async def list_presets():
    presets = read_presets(PRESETS_PATH)
    return {"presets": [_preset_payload(n, p) for n, p in presets.items()]}


@app.post("/api/presets")
async def save_preset(body: dict):
    try:
        name = preset_name(body.get("name"))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    presets = read_presets(PRESETS_PATH)
    if body.get("createOnly") and name in presets:
        return JSONResponse({"ok": False, "error": "Preset already exists."},
                            status_code=409)
    cur = engine.current()
    presets[name] = {"effect": cur["effect"], "params": cur["params"],
                     "master": engine.master}
    _atomic_write_json(PRESETS_PATH, presets)
    return {"ok": True, "preset": _preset_payload(name, presets[name])}


@app.post("/api/presets/{name}/apply")
async def apply_preset(name: str):
    presets = read_presets(PRESETS_PATH)
    p = presets.get(name)
    if not p:
        return JSONResponse({"ok": False, "error": "unknown preset"},
                            status_code=404)
    effect = p.get("effect", "off")
    if not engine.set_effect(effect, p.get("params") or None):
        return _effect_error(effect)
    m = p.get("master") or {}
    engine.set_master(m.get("brightness"), m.get("gamma"))
    _save_settings()
    return {"ok": True, "preset": _preset_payload(name, p)}


@app.delete("/api/presets/{name}")
async def delete_preset(name: str):
    presets = read_presets(PRESETS_PATH)
    if name not in presets:
        return JSONResponse({"ok": False, "error": "unknown preset"},
                            status_code=404)
    del presets[name]
    _atomic_write_json(PRESETS_PATH, presets)
    return {"ok": True}


# -- WebSocket preview --------------------------------------------------------
@app.websocket("/ws")
async def ws(sock: WebSocket):
    """Preview stream. Server->client only:

    - BINARY at ~30 Hz: raw uint8 RGB bytes, led_count*3, layout unit order.
    - TEXT "meta" JSON at 1 Hz and immediately on any state change (and
      once on subscribe). Clients send nothing; control stays REST.
    """
    await sock.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=4)
    engine.subscribe(queue)
    try:
        await sock.send_text(engine.meta_json())
        while True:
            kind, payload = await queue.get()
            if kind == "frame":
                await sock.send_bytes(payload)
            else:
                await sock.send_text(payload)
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
    # AURORA_HOST=<LAN/VPN ip> lets other devices drive the wall while
    # this box sits console-attached. Default stays loopback-only.
    host = os.environ.get("AURORA_HOST", "127.0.0.1")
    port = int(os.environ.get("AURORA_PORT", "8321"))
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
