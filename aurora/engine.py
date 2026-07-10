"""Render loop: effect -> LED colors -> hardware + preview subscribers."""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

from .bridge import Bridge
from .effects import EFFECTS, Effect, decode_image
from .layout import Layout

log = logging.getLogger("aurora.engine")

FPS = 30.0
RECONCILE_TICKS = int(FPS * 3)   # compare layout ids to hardware every ~3s


class Engine:
    def __init__(self, bridge: Bridge, layout: Layout):
        self.bridge = bridge
        self.layout = layout
        self.layout_save_cb = None            # set by server; persists layout
        self._effect: Effect = EFFECTS["wavefront"]()
        self._image_panel = EFFECTS["image"]()  # persistent: uploads survive switches
        self._identify_uid: str | None = None
        self._identify_until = 0.0
        self._sweep_start: float | None = None
        self._sweep_per = 3.0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._subscribers: list = []
        self._loop = None
        self._positions = np.array(layout.all_led_positions())
        self._led_ids = layout.all_led_ids()
        self._last_hw_ids: list[int] | None = None
        self._t0 = time.monotonic()

    # -- control ------------------------------------------------------------
    def set_effect(self, name: str, params: dict | None = None) -> bool:
        cls = EFFECTS.get(name)
        if not cls:
            return False
        with self._lock:
            if name == "image":
                self._effect = self._image_panel
            elif self._effect.name != name:
                self._effect = cls()
            if params:
                self._effect.set_params(params)
            if name == "off":
                self.bridge.release()
        return True

    def set_params(self, params: dict):
        with self._lock:
            self._effect.set_params(params)

    def current(self) -> dict:
        with self._lock:
            return {"effect": self._effect.name, "params": dict(self._effect.p)}

    def load_image(self, data: bytes) -> bool:
        try:
            frames = decode_image(data)   # heavy work OUTSIDE the render lock
        except Exception as e:
            log.warning("image decode failed: %s", e)
            return False
        if not frames:
            return False
        with self._lock:
            self._image_panel.frames = frames
            self._effect = self._image_panel
        return True

    def identify(self, uid: str, seconds: float = 6.0):
        with self._lock:
            self._identify_uid = uid
            self._identify_until = time.monotonic() + seconds

    def sweep(self, per_unit: float = 3.0):
        """Light each unit solid white in chain order, one at a time."""
        with self._lock:
            self._sweep_per = max(1.0, min(10.0, float(per_unit)))
            self._sweep_start = time.monotonic()

    def refresh_layout(self):
        with self._lock:
            self._positions = np.array(self.layout.all_led_positions())
            self._led_ids = self.layout.all_led_ids()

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
                    # LED 0 red, LED 1 green — calibrates ring rotation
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
        self._last_hw_ids = hw_ids
        with self._lock:
            changed = self.layout.rebind_led_ids(hw_ids)
            self._positions = np.array(self.layout.all_led_positions())
            self._led_ids = self.layout.all_led_ids()
        if changed:
            log.info("layout rebound to hardware ids (%d LEDs)", len(hw_ids))
            if self.layout_save_cb:
                try:
                    self.layout_save_cb()
                except Exception as e:
                    log.warning("layout save failed: %s", e)

    def _run(self):
        period = 1.0 / FPS
        tick = 0
        while not self._stop.is_set():
            start = time.monotonic()
            tick += 1
            if tick % RECONCILE_TICKS == 0:
                self._reconcile_with_hardware()

            with self._lock:
                effect = self._effect
                positions = self._positions
                led_ids = self._led_ids
                overlay_uid, overlay_mode = self._active_overlay(start)

            t = start - self._t0
            try:
                colors = effect.render(t, positions)
            except Exception as e:
                log.exception("effect render failed: %s", e)
                colors = np.zeros((len(led_ids), 3), dtype=np.uint8)
            if overlay_uid:
                colors = self._apply_overlay(colors, overlay_uid,
                                             overlay_mode, start)

            # identify/sweep must reach the metal even when the show is off
            if effect.name != "off" or overlay_uid:
                pairs = [(led_ids[i], tuple(int(v) for v in colors[i]))
                         for i in range(len(led_ids))]
                self.bridge.push_frame(pairs)

            if self._loop and self._subscribers:
                msg = {"colors": colors.reshape(-1).tolist(),
                       "overlay": overlay_uid, "mode": overlay_mode}
                for q in list(self._subscribers):
                    self._loop.call_soon_threadsafe(_offer, q, msg)

            elapsed = time.monotonic() - start
            self._stop.wait(max(0.0, period - elapsed))


def _offer(queue, msg):
    """Drop-oldest delivery so a slow client never stalls the engine."""
    try:
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(msg)
    except Exception:
        pass
