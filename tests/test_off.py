"""Explicit Off stops calibration; new calibration still works while off."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from aurora.engine import Engine
from aurora.layout import Layout


def test_off_cancels_identify_and_underlying_sweep_during_fade():
    bridge = SimpleNamespace(status={}, release=Mock())
    engine = Engine(bridge, Layout.default_from_led_ids(list(range(1, 17))))
    engine._fade_dur = 0.4
    engine._last_frame = np.ones((16, 3), dtype=np.uint8)
    engine.sweep()
    engine.identify("fan-1")
    assert json.loads(engine.meta_json())["mode"] == "identify"

    assert engine.set_effect("off")
    meta = json.loads(engine.meta_json())
    assert meta["mode"] is None and meta["overlay"] is None
    assert engine._fade_snap is not None
    bridge.release.assert_not_called()  # the render loop finishes the fade


def test_repeat_off_cancels_new_calibration_when_already_off():
    bridge = SimpleNamespace(status={}, release=Mock())
    engine = Engine(bridge, Layout.default_from_led_ids(list(range(1, 9))))
    assert engine.set_effect("off")
    for mode in ("sweep", "identify"):
        if mode == "sweep":
            engine.sweep()
        else:
            engine.identify("fan-0")
        assert json.loads(engine.meta_json())["mode"] == mode
        bridge.release.reset_mock()
        assert engine.set_effect("off")
        assert json.loads(engine.meta_json())["mode"] is None
        bridge.release.assert_called_once_with()
