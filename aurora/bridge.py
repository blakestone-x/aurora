"""iCUE SDK bridge: connection lifecycle + frame pushing.

The iCUE SDK server only runs while the Windows session is local and
unlocked (RDP suspends it). The bridge therefore treats hardware as an
optional sink: it retries connection in the background forever and the
rest of Aurora keeps rendering to the simulator regardless.
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("aurora.bridge")

try:
    from cuesdk import (CueSdk, CorsairDeviceFilter, CorsairDeviceType,
                        CorsairError, CorsairLedColor, CorsairAccessLevel)
    HAVE_SDK = True
except ImportError:  # dev box without the package
    HAVE_SDK = False


class Bridge:
    RETRY_SECONDS = 10.0

    def __init__(self):
        self._sdk = None
        self._lock = threading.Lock()
        self._state = "disconnected"   # disconnected | connecting | connected
        self._device_id: str | None = None
        self._device_model: str | None = None
        self._led_ids: list[int] = []
        self._have_control = False
        self._consec_failures = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- public surface -----------------------------------------------------
    @property
    def status(self) -> dict:
        return {
            "sdk_available": HAVE_SDK,
            "state": self._state,
            "device": self._device_model,
            "led_count": len(self._led_ids),
        }

    @property
    def led_ids(self) -> list[int]:
        return list(self._led_ids)

    def start(self):
        if not HAVE_SDK:
            log.warning("cuesdk not installed - simulator only")
            return
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="aurora-bridge")
        self._thread.start()

    def stop(self):
        self._stop.set()
        with self._lock:
            self._release()

    def push_frame(self, id_color_pairs: list[tuple[int, tuple[int, int, int]]]) -> bool:
        """Push one frame of (led_id, (r, g, b)) to hardware. Returns success."""
        with self._lock:
            if self._state != "connected" or not self._device_id:
                return False
            if not self._have_control:
                err = self._sdk.request_control(
                    self._device_id, CorsairAccessLevel.CAL_ExclusiveLightingControl)
                if err != CorsairError.CE_Success:
                    return False
                self._have_control = True
            colors = [CorsairLedColor(id=i, r=c[0], g=c[1], b=c[2], a=255)
                      for i, c in id_color_pairs]
            err = self._sdk.set_led_colors(self._device_id, colors)
            if err != CorsairError.CE_Success:
                # Transient failures (device busy, hub replug) are normal;
                # only declare the session dead after ~3s of solid failure.
                self._consec_failures += 1
                self._release()
                if self._consec_failures > 90:
                    log.warning("set_led_colors failing (%s) - dropping session", err)
                    self._handle_drop()
                    self._consec_failures = 0
                return False
            self._consec_failures = 0
            return True

    def release(self):
        """Hand lighting back to iCUE (e.g. when no effect is active)."""
        with self._lock:
            self._release()

    # -- internals ------------------------------------------------------------
    def _release(self):
        if self._sdk and self._device_id and self._have_control:
            try:
                self._sdk.release_control(self._device_id)
            except Exception:
                pass
        self._have_control = False

    def _handle_drop(self):
        self._release()
        self._state = "disconnected"
        self._device_id = None
        self._led_ids = []
        self._teardown_sdk()

    def _on_session_state(self, evt):
        s = str(evt.state)
        log.info("session state -> %s", s)
        if "Connected" in s and "Lost" not in s:
            self._state = "connected"
        elif any(k in s for k in ("Lost", "Closed", "Refused", "Timeout")):
            with self._lock:
                self._handle_drop()

    def _run(self):
        while not self._stop.is_set():
            if self._state != "connected":
                self._try_connect()
            elif not self._device_id:
                self._enumerate()
            self._stop.wait(self.RETRY_SECONDS)

    def _try_connect(self):
        try:
            # Always start from a fresh client: iCUESDK.x64's internal
            # retry loop dies with STATUS_ILLEGAL_INSTRUCTION (0xC000001D)
            # ~20s after a connect that never lands, taking the whole
            # process with it. Never reuse (or leave running) a client
            # whose connect window expired.
            self._sdk = CueSdk()
            self._state = "connecting"
            self._sdk.connect(self._on_session_state)
            deadline = time.time() + 8
            while time.time() < deadline and self._state != "connected":
                if self._stop.wait(0.25):
                    return
            if self._state == "connected":
                log.info("SDK connected")
                self._enumerate()
            elif self._state == "connecting":
                # only demote if the callback hasn't flipped us meanwhile
                self._state = "disconnected"
        except Exception as e:
            log.warning("connect failed: %s", e)
            self._state = "disconnected"
        if self._state != "connected":
            self._teardown_sdk()

    def _teardown_sdk(self):
        """Stop the native client's internal retry loop dead."""
        sdk, self._sdk = self._sdk, None
        if sdk is not None:
            try:
                sdk.disconnect()
            except Exception:
                pass

    def _enumerate(self):
        try:
            devices, err = self._sdk.get_devices(
                CorsairDeviceFilter(device_type_mask=CorsairDeviceType.CDT_All))
            if err != CorsairError.CE_Success or not devices:
                return
            # Single-hub setup: take the device with the most LEDs.
            best, best_n = None, -1
            for d in devices:
                positions, perr = self._sdk.get_led_positions(d.device_id)
                n = len(positions) if perr == CorsairError.CE_Success and positions else 0
                if n > best_n:
                    best, best_n = d, n
            if not best or best_n <= 0:
                return
            positions, _ = self._sdk.get_led_positions(best.device_id)
            info, _ = self._sdk.get_device_info(best.device_id)
            with self._lock:
                self._device_id = best.device_id
                self._device_model = getattr(info, "model", "unknown")
                # keep REPORTED order — it is the hub's daisy-chain port
                # order, which is what the layout chunks fans from
                self._led_ids = [p.id for p in positions]
            log.info("device: %s (%d LEDs)", self._device_model, best_n)
        except Exception as e:
            log.warning("enumerate failed: %s", e)
