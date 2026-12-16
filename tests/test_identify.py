"""Identify must never dim the wall for a missing or reassigned target."""
import json
from types import SimpleNamespace

import pytest

from aurora.engine import Engine
from aurora.layout import Layout


def make_engine():
    ids = list(range(1, 17))
    return Engine(SimpleNamespace(status={}, led_ids=ids), Layout.default_from_led_ids(ids))


def test_missing_target_does_not_interrupt_calibration():
    engine = make_engine()
    assert not engine.identify("fan-99")
    assert json.loads(engine.meta_json())["overlay"] is None

    engine.sweep()
    assert not engine.identify("pump")
    assert json.loads(engine.meta_json())["mode"] == "sweep"

    assert engine.identify("fan-1")
    assert not engine.identify("fan-2")
    assert json.loads(engine.meta_json())["overlay"] == "fan-1"


@pytest.mark.parametrize("target,remaining,expected", [
    ("fan-1", range(1, 9), None),      # target disappeared
    ("fan-0", range(9, 17), None),     # another fan took its number
    ("fan-0", range(1, 9), "fan-0"),  # same fan, another removed
])
def test_rebind_keeps_only_the_same_target(target, remaining, expected):
    engine = make_engine()
    engine.identify(target)
    engine.bridge.led_ids = list(remaining)
    engine._reconcile_with_hardware()
    assert json.loads(engine.meta_json())["overlay"] == expected


@pytest.mark.parametrize("effect", ["off", "helix"])
def test_stop_calibration_clears_hidden_sweep_without_restarting_show(effect):
    engine = make_engine()
    engine.bridge.release = lambda: None
    assert engine.set_effect(effect)
    active = engine._effect
    for blink in (False, True):
        engine.sweep()
        if blink:
            assert engine.identify("fan-1")
        assert json.loads(engine.meta_json())["mode"] == ("identify" if blink else "sweep")
        engine.stop_calibration()
        assert json.loads(engine.meta_json())["overlay"] is None
        assert engine._effect is active
