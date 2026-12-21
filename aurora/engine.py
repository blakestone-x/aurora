"""Render loop: effect -> LED colors -> hardware + preview subscribers."""
from __future__ import annotations

import ctypes
import json
import logging
import os
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from copy import deepcopy
from uuid import uuid4

import numpy as np

from .bridge import Bridge
from .effects import EFFECTS, Effect, ImageFrameLimitError, decode_image
from .layout import Layout

log = logging.getLogger("aurora.engine")

FPS = 30.0
RECONCILE_TICKS = int(FPS * 3)   # compare layout ids to hardware every ~3s
META_INTERVAL = 1.0              # seconds between periodic WS meta messages
TELEMETRY_WINDOW = 150           # frames (~5s) for rolling fps / frame_ms

# One clock for everything the engine timestamps. On Windows + Python 3.12
# time.monotonic() is GetTickCount64 (15.6ms resolution) -- useless for
# frame timing; perf_counter is QueryPerformanceCounter (sub-us).
_now = time.perf_counter


def _fade_seconds() -> float:
    try:
        return max(0.0, float(os.environ.get("AURORA_FADE_MS", "400"))) / 1000.0
    except ValueError:
        return 0.4


def _timer_period(enable: bool):
    """Raise the Windows timer resolution to 1ms while the loop runs.

    Event.wait() otherwise quantizes to ~15.6ms and a 30 FPS loop
    lands at ~21 FPS.
    """
    if sys.platform != "win32":
        return
    try:
        fn = (ctypes.windll.winmm.timeBeginPeriod if enable
              else ctypes.windll.winmm.timeEndPeriod)
        fn(1)
    except Exception:
        pass


class Engine:
    def __init__(self, bridge: Bridge, layout: Layout):
        self.bridge = bridge
        self.layout = layout
        self._layout_epoch = uuid4().hex
        self._layout_revision = 0
        self.layout_save_cb = None            # set by server; persists layout
        self._effect: Effect = EFFECTS["wavefront"]()
        self._image_panel = EFFECTS["image"]()  # persistent: uploads survive switches
        self._identify_uid: str | None = None
        self._identify_until = 0.0
        self._sweep_start: float | None = None
        self._sweep_per = 3.0
        self._lock = threading.Lock()
        # Manual saves and hardware rebinds serialize their layout writes.
        # The frame/state lock is not held during a manual disk write.
        self._layout_write_lock = threading.Lock()
        self._stop = threading.Event()
        self._subscribers: list = []
        self._loop = None
        self._positions = np.array(layout.all_led_positions())
        self._led_ids = layout.all_led_ids()
        self._last_hw_ids: list[int] | None = None
        self._t0 = _now()
        # crossfade: snapshot of the frame on the wall when the effect
        # switched; blended into the incoming effect over _fade_dur
        self._fade_dur = _fade_seconds()
        self._fade_snap: np.ndarray | None = None
        self._fade_t0 = 0.0
        self._last_frame: np.ndarray | None = None
        self._was_pushing = False
        # master output stage, applied after effect + overlays
        self._master_brightness = 1.0
        self._master_gamma = 1.0
        # telemetry
        self._frame_ms: deque[float] = deque(maxlen=TELEMETRY_WINDOW)
        self._frame_stamps: deque[float] = deque(maxlen=TELEMETRY_WINDOW)
        self._frames_pushed = 0
        self._frames_dropped = 0
        self._last_meta_key = None
        self._last_meta_sent = 0.0

    # -- control ------------------------------------------------------------
    def set_effect(self, name: str, params: dict | None = None,
                   fade: bool = True) -> bool:
        cls = EFFECTS.get(name)
        if not cls:
            return False
        with self._lock:
            old = self._effect
            if name == "image":
                # Presets persist parameters, not pixels. Keep the current
                # effect instead of switching to an empty black panel.
                if not self._image_panel.frames:
                    return False
                new = self._image_panel
            elif old.name != name:
                new = cls()
            else:
                new = old
            if params:
                new.set_params(params)
            if new is not old:
                if fade and self._fade_dur > 0 and self._last_frame is not None:
                    # freeze what is on the wall right now (also correct
                    # when switching mid-fade) and blend toward the new
                    # effect in the render loop -- no pop, no dropped frame
                    self._fade_snap = self._last_frame.copy()
                    self._fade_t0 = _now()
                else:
                    self._fade_snap = None
                self._effect = new
            if name == "off":
                # Explicit Off cancels calibration too, including a sweep
                # hidden by identify. Later calibration still works while off.
                self._clear_calibration_locked()
            if name == "off" and self._fade_snap is None:
                # immediate off (no fade running): hand back to iCUE now;
                # a fade-out releases from the loop when it completes
                self.bridge.release()
        return True

    def set_params(self, params: dict, expected_effect: str | None = None) -> bool:
        with self._lock:
            if expected_effect is not None and self._effect.name != expected_effect:
                return False
            self._effect.set_params(params)
            return True

    def set_master(self, brightness=None, gamma=None) -> dict:
        with self._lock:
            if brightness is not None:
                try:
                    self._master_brightness = min(1.0, max(0.0, float(brightness)))
                except (TypeError, ValueError):
                    pass
            if gamma is not None:
                try:
                    self._master_gamma = min(3.0, max(0.5, float(gamma)))
                except (TypeError, ValueError):
                    pass
        return self.master

    @property
    def master(self) -> dict:
        return {"brightness": round(self._master_brightness, 4),
                "gamma": round(self._master_gamma, 4)}

    def current(self) -> dict:
        with self._lock:
            return {"effect": self._effect.name, "params": dict(self._effect.p)}

    def image_params(self) -> dict:
        """Snapshot only controls, even when another effect is active."""
        with self._lock:
            return dict(self._image_panel.p)

    def restore_image_params(self, params: dict):
        """Prime the next upload without activating an empty panel."""
        with self._lock:
            self._image_panel.set_params(params)

    def load_image(self, data: bytes) -> bool:
        try:
            frames = decode_image(data)   # heavy work OUTSIDE the render lock
        except ImageFrameLimitError:
            # Let the upload route explain the limit. Do not change playback.
            raise
        except Exception as e:
            log.warning("image decode failed: %s", e)
            return False
        if not frames:
            return False
        with self._lock:
            # Publish frames and a fresh playback clock together. The render
            # thread may still be sampling the previous panel outside this lock.
            panel = EFFECTS["image"](**self._image_panel.p)
            panel.frames = frames
            panel.view = self._image_panel.view
            self._image_panel = self._effect = panel
            # Uploads start immediately. Do not blend their first frames
            # with a snapshot from an interrupted effect switch.
            self._fade_snap = None
        return True

    def _unit_leds(self, uid: str | None) -> list[int] | None:
        return next((u.led_ids for u in self.layout.units if u.uid == uid), None)

    def identify(self, uid: str, seconds: float = 6.0) -> bool:
        with self._lock:
            if not self._unit_leds(uid):
                return False
            self._identify_uid = uid
            self._identify_until = _now() + seconds
            return True

    def sweep(self, per_unit: float = 3.0):
        """Light each unit solid white in chain order, one at a time."""
        with self._lock:
            self._sweep_per = max(1.0, min(10.0, float(per_unit)))
            self._sweep_start = _now()
            self._identify_uid = None   # sweep wins over a running identify

    def _clear_calibration_locked(self):
        self._identify_uid = None
        self._sweep_start = None

    def stop_calibration(self):
        """Drop both overlays without restarting the effect or its fade."""
        with self._lock:
            self._clear_calibration_locked()

    def refresh_layout(self):
        with self._lock:
            self._positions = np.array(self.layout.all_led_positions())
            self._led_ids = self.layout.all_led_ids()

    def layout_snapshot(self) -> dict:
        return self.layout_readback()[0]

    def layout_readback(self) -> tuple[dict, dict]:
        """Sample the active layout and its process-local receipt together."""
        with self._lock:
            return self.layout.to_dict(), {
                "epoch": self._layout_epoch,
                "revision": self._layout_revision,
            }

    def commit_layout_patch(self, patch: dict, save: Callable[[Layout], None]) -> bool:
        """Stage an operator change; publish only after its saved file is replaced."""
        with self._layout_write_lock:
            candidate = deepcopy(self.layout)
            if not candidate.apply_patch(patch):
                return False
            # Build the complete renderer mapping before any durable change.
            positions = np.array(candidate.all_led_positions())
            led_ids = candidate.all_led_ids()
            save(candidate)
            with self._lock:
                self.layout.units = candidate.units
                self._positions = positions
                self._led_ids = led_ids
                self._layout_revision += 1
        return True

    # -- telemetry ------------------------------------------------------------
    def telemetry(self) -> dict:
        with self._lock:   # render thread appends under the same lock
            stamps = list(self._frame_stamps)
            times = sorted(self._frame_ms)
        fps = 0.0
        if len(stamps) >= 2 and stamps[-1] > stamps[0]:
            fps = (len(stamps) - 1) / (stamps[-1] - stamps[0])
        mean = sum(times) / len(times) if times else 0.0
        p95 = times[min(len(times) - 1, int(len(times) * 0.95))] if times else 0.0
        return {
            "fps": round(fps, 1),
            "frame_ms": round(mean, 2),
            "frame_ms_p95": round(p95, 2),
            "frames_pushed": self._frames_pushed,
            "frames_dropped": self._frames_dropped,
            "uptime_s": round(_now() - self._t0, 1),
        }

    # -- WS meta ---------------------------------------------------------------
    def _meta_dict(self, overlay_uid, overlay_mode, effect: Effect) -> dict:
        b = self.bridge.status
        return {
            "type": "meta",
            "overlay": overlay_uid,
            "mode": overlay_mode,
            "effect": effect.name,
            "params": dict(effect.p),
            "master": self.master,
            "bridge": {"state": b.get("state"), "reason": b.get("reason"),
                       "device": b.get("device"),
                       "led_count": b.get("led_count", 0)},
            "telemetry": self.telemetry(),
            "led_count": len(self._led_ids),
        }

    def meta_json(self) -> str:
        with self._lock:
            effect = self._effect
            overlay_uid, overlay_mode = self._active_overlay(_now())
        return json.dumps(self._meta_dict(overlay_uid, overlay_mode, effect))

    # -- preview subscriptions (WebSocket) -----------------------------------
    def attach_loop(self, loop):
        self._loop = loop

    def subscribe(self, queue):
        self._subscribers.append(queue)

    def unsubscribe(self, queue):
        if queue in self._subscribers:
            self._subscribers.remove(queue)

    # -- loop -----------------------------------------------------------------
    def start(self):
        threading.Thread(target=self._run, daemon=True, name="aurora-engine").start()

    def stop(self):
        self._stop.set()

    def _active_overlay(self, now: float) -> tuple[str | None, str | None]:
        """Returns (uid, mode) under the caller's lock. mode: identify|sweep."""
        if self._identify_uid:
            if now <= self._identify_until:
                return self._identify_uid, "identify"
            self._identify_uid = None
        if self._sweep_start is not None:
            idx = int((now - self._sweep_start) / self._sweep_per)
            if idx < len(self.layout.units):
                return self.layout.units[idx].uid, "sweep"
            self._sweep_start = None
        return None, None

    def _apply_overlay(self, colors: np.ndarray, uid: str, mode: str,
                       now: float) -> np.ndarray:
        colors = colors // 6  # dim the show so the target pops
        offset = 0
        blink = 255 if int(now * 4) % 2 == 0 else 40
        for u in self.layout.units:
            n = u.led_count
            if u.uid == uid:
                if mode == "identify":
                    # LED 0 red, LED 1 green -- calibrates ring rotation
                    colors[offset:offset + n] = (blink, blink, blink)
                    colors[offset] = (255, 0, 0)
                    if n > 1:
                        colors[offset + 1] = (0, 255, 0)
                else:
                    colors[offset:offset + n] = (255, 255, 255)
            offset += n
        return colors

    def _reconcile_with_hardware(self):
        """Rebind layout LED ids to what the hub actually reports.

        The layout flattens units fans-first while the hub reports the
        pump block first, so compare against the last hardware snapshot
        (not the layout's flat order) to avoid rebinding every cycle.
        """
        hw_ids = self.bridge.led_ids
        if not hw_ids or hw_ids == self._last_hw_ids:
            return
        # A slow manual save must not stop frames at a reconnect. Leave the
        # hardware snapshot unconsumed so the next reconciliation can retry.
        if not self._layout_write_lock.acquire(blocking=False):
            return
        try:
            self._last_hw_ids = hw_ids
            with self._lock:
                target = self._unit_leds(self._identify_uid)
                changed = self.layout.rebind_led_ids(hw_ids)
                # Fan numbers can disappear or be reused when the chain changes.
                if changed and target != self._unit_leds(self._identify_uid):
                    self._identify_uid = None
                self._positions = np.array(self.layout.all_led_positions())
                self._led_ids = self.layout.all_led_ids()
                if changed:
                    self._layout_revision += 1
            if changed:
                log.info("layout rebound to hardware ids (%d LEDs)", len(hw_ids))
                if self.layout_save_cb:
                    try:
                        self.layout_save_cb()
                    except Exception as e:
                        log.warning("layout save failed: %s", e)
        finally:
            self._layout_write_lock.release()

    def _run(self):
        period = 1.0 / FPS
        tick = 0
        self._t0 = _now()
        next_t = self._t0 + period
        _timer_period(True)
        try:
            while not self._stop.is_set():
                start = _now()
                tick += 1
                if tick % RECONCILE_TICKS == 0:
                    self._reconcile_with_hardware()

                with self._lock:
                    effect = self._effect
                    positions = self._positions
                    led_ids = self._led_ids
                    overlay_uid, overlay_mode = self._active_overlay(start)
                    fade_snap = self._fade_snap
                    fade_t0 = self._fade_t0
                    master_b = self._master_brightness
                    master_g = self._master_gamma

                t = start - self._t0
                try:
                    colors = effect.render(t, positions)
                except Exception as e:
                    log.exception("effect render failed: %s", e)
                    colors = np.zeros((len(led_ids), 3), dtype=np.uint8)

                # crossfade: blend the frozen outgoing frame into the
                # incoming effect over AURORA_FADE_MS (default 400ms)
                fading = False
                if fade_snap is not None:
                    k = ((start - fade_t0) / self._fade_dur
                         if self._fade_dur > 0 else 1.0)
                    if k >= 1.0 or fade_snap.shape != colors.shape:
                        with self._lock:
                            # only clear the fade WE rendered — set_effect may
                            # have just installed a fresh snapshot (spam-click)
                            if self._fade_snap is fade_snap:
                                self._fade_snap = None
                    else:
                        fading = True
                        k = k * k * (3.0 - 2.0 * k)   # smoothstep
                        colors = (fade_snap.astype(np.float32) * (1.0 - k)
                                  + colors.astype(np.float32) * k
                                  + 0.5).astype(np.uint8)

                with self._lock:
                    self._last_frame = colors   # pre-overlay: fades start here

                if overlay_uid:
                    colors = self._apply_overlay(colors, overlay_uid,
                                                 overlay_mode, start)

                # master brightness + gamma, after effect and overlays
                if master_b < 1.0 or master_g != 1.0:
                    f = colors.astype(np.float32) / 255.0
                    colors = (np.power(f, master_g) * master_b * 255.0
                              + 0.5).astype(np.uint8)

                # identify/sweep must reach the metal even when the show is
                # off; a fade-out keeps pushing until it completes
                pushing = effect.name != "off" or overlay_uid or fading
                if pushing:
                    pairs = [(led_ids[i], tuple(int(v) for v in colors[i]))
                             for i in range(len(led_ids))]
                    self.bridge.push_frame(pairs)
                elif self._was_pushing:
                    # off and nothing left to show: hand back to iCUE
                    self.bridge.release()
                self._was_pushing = bool(pushing)

                if self._loop and self._subscribers:
                    payload = colors.tobytes()   # raw RGB, layout unit order
                    for q in list(self._subscribers):
                        self._loop.call_soon_threadsafe(
                            _offer, q, ("frame", payload))
                    bs = self.bridge.status
                    meta_key = (overlay_uid, overlay_mode, effect.name,
                                tuple(sorted(effect.p.items())),
                                master_b, master_g,
                                bs.get("state"), bs.get("reason"),
                                bs.get("device"), bs.get("led_count"),
                                len(led_ids))
                    if (meta_key != self._last_meta_key
                            or start - self._last_meta_sent >= META_INTERVAL):
                        self._last_meta_key = meta_key
                        self._last_meta_sent = start
                        meta = json.dumps(self._meta_dict(
                            overlay_uid, overlay_mode, effect))
                        for q in list(self._subscribers):
                            self._loop.call_soon_threadsafe(
                                _offer, q, ("meta", meta))

                self._frames_pushed += 1
                done = _now()
                work = done - start
                with self._lock:   # telemetry() snapshots under the same lock
                    self._frame_ms.append(work * 1000.0)
                    self._frame_stamps.append(start)
                if work > period:
                    self._frames_dropped += 1
                # deadline pacing: absorbs Event.wait jitter without drift
                delay = next_t - done
                if delay <= 0.0:
                    next_t = done + period   # overran; reset the schedule
                else:
                    next_t += period
                    self._stop.wait(delay)
        finally:
            _timer_period(False)


def _offer(queue, msg):
    """Drop-oldest delivery so a slow client never stalls the engine."""
    try:
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(msg)
    except Exception:
        pass
