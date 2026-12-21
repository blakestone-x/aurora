"""Hub reconnects: exercise real reconciliation without an SDK or device."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest

from aurora.engine import Engine
from aurora.layout import Layout, SlotConflict

PUMP = list(range(0xB0001, 0xB0015))
A = list(range(0xC0021, 0xC0029))
B = list(range(0xC0011, 0xC0019))
C = list(range(0xC0031, 0xC0039))


def test_pump_first_reconnect_does_not_rewrite_identical_layout():
    ids = PUMP + A + B
    layout = Layout.default_from_led_ids(ids)
    engine = Engine(SimpleNamespace(led_ids=ids), layout)
    saves = []
    engine.layout_save_cb = lambda: saves.append(layout.to_dict())
    initial = engine.layout_readback()
    engine._reconcile_with_hardware()
    assert engine.layout_readback() == initial
    assert saves == []
    assert layout.all_led_ids() == A + B + PUMP


def test_fan_added_then_removed_preserves_surviving_calibration(tmp_path):
    layout = Layout.default_from_led_ids(PUMP + A)
    layout.apply_patch({"uid": "fan-0", "slot": "top-2", "rotation_deg": 45,
                        "flipped": True, "label": "Radiator"})
    layout.apply_patch({"uid": "pump", "rotation_deg": 18, "label": "CPU"})
    original = layout.to_dict()
    path = tmp_path / "layout.json"
    bridge = SimpleNamespace(led_ids=PUMP + A + B)
    engine = Engine(bridge, layout)
    engine.layout_save_cb = lambda: layout.save(path)
    engine._reconcile_with_hardware()
    first, added, pump = Layout.load(path).units
    assert first.label == "Radiator" and first.slot == "top-2"
    assert added.slot != first.slot
    assert pump.label == "CPU"
    bridge.led_ids = PUMP + A
    engine._reconcile_with_hardware()
    assert Layout.load(path).to_dict() == original


def test_changed_mix_matches_blocks_not_indices():
    layout = Layout.default_from_led_ids(A + B)
    layout.apply_patch({"uid": "fan-1", "label": "Deck", "slot": "deck-3"})
    assert layout.rebind_led_ids(B + C + A)
    assert layout.units[0].label == "Deck"
    assert layout.units[0].slot == "deck-3"
    assert layout.units[1].label == "Fan 2"
    assert layout.units[2].label == "Fan 3"
    assert layout.all_led_ids() == B + C + A


def test_same_mix_preserves_index_calibration_on_id_renumbering():
    layout = Layout.default_from_led_ids(A)
    layout.apply_patch({"uid": "fan-0", "rotation_deg": 90})
    assert layout.rebind_led_ids(C)
    assert layout.units[0].rotation_deg == 90
    assert layout.all_led_ids() == C


def test_fan_swap_persists_both_mounts_without_moving_calibration(tmp_path):
    layout = Layout.default_from_led_ids(A + B + PUMP)
    layout.apply_patch({"uid": "fan-1", "rotation_deg": 45, "flipped": True})
    assert layout.apply_patch({"uid": "fan-0", "slot": "top-2", "swapWith": "fan-1"})
    path = tmp_path / "layout.json"
    layout.save(path)
    restored = Layout.load(path)
    first, second, pump = restored.units
    assert (first.slot, second.slot, pump.slot) == ("top-2", "top-1", "pump")
    assert not first.flipped and first.rotation_deg == 0
    assert second.flipped and second.rotation_deg == 45
    assert restored.all_led_ids() == A + B + PUMP
    assert restored.apply_patch({"uid": "fan-0", "slot": "wall-1", "swapWith": None})
    assert (first.slot, second.slot) == ("wall-1", "top-1")


def test_stale_or_ambiguous_mount_rejects_whole_patch():
    layout = Layout.default_from_led_ids(A + B + C + PUMP)
    for slot, target in [("top-2", "fan-2"), ("top-2", None), ("wall-1", "fan-1"),
                         ("pump", "pump"), ("top-2", "fan-1")]:
        if target == "fan-1" and slot == "top-2":
            # Legacy direct moves can leave two fans in the same position.
            layout.apply_patch({"uid": "fan-2", "slot": "top-2"})
        before = layout.to_dict()
        with pytest.raises(SlotConflict):
            layout.apply_patch({"uid": "fan-0", "slot": slot, "swapWith": target,
                                "rotation_deg": 90})
        assert layout.to_dict() == before

def test_rebind_defers_to_manual_persister_then_saves_the_committed_calibration(tmp_path):
    layout = Layout.default_from_led_ids(A + B + PUMP)
    bridge = SimpleNamespace(led_ids=A + B + C + PUMP)
    engine = Engine(bridge, layout)
    path = tmp_path / "layout.json"
    staged, release = Event(), Event()
    saves = []

    def pause_save(candidate):
        staged.set()
        assert release.wait(5)
        candidate.save(path)

    def rebind_save():
        layout.save(path)
        saves.append(layout.to_dict())

    engine.layout_save_cb = rebind_save
    initial, receipt = engine.layout_readback()
    assert receipt["revision"] == 0
    with ThreadPoolExecutor(2) as tasks:
        install = tasks.submit(engine.commit_layout_patch,
                               {"uid": "fan-0", "rotation_deg": 35}, pause_save)
        try:
            assert staged.wait(3)
            tasks.submit(engine._reconcile_with_hardware).result(timeout=1)
            assert not saves
            assert engine.layout_readback() == (initial, receipt)
        finally:
            release.set()
        assert install.result(timeout=3)

    assert engine.layout_readback()[1] == {**receipt, "revision": 1}
    engine._reconcile_with_hardware()
    assert engine.layout_readback()[1] == {**receipt, "revision": 2}
    assert len(saves) == 1
    installed = Layout.load(path)
    assert len(installed.units) == 4
    assert installed.units[0].rotation_deg == 35
    assert installed.to_dict() == engine.layout_snapshot()

def test_failed_manual_layout_commit_publishes_neither_mount(tmp_path):
    live = Layout.default_from_led_ids(A + B + PUMP)
    engine = Engine(SimpleNamespace(led_ids=[]), live)
    path = tmp_path / "layout.json"
    live.save(path)
    disk = path.read_bytes()
    previous = engine.layout_snapshot()
    positions = engine._positions.copy()

    def fail(staged):
        assert staged.units[0].slot == "top-2" and staged.units[1].slot == "top-1"
        assert staged.units[0].rotation_deg == 35
        raise OSError("synthetic save failure")

    with pytest.raises(OSError):
        engine.commit_layout_patch(
            {"uid": "fan-0", "slot": "top-2", "swapWith": "fan-1", "rotation_deg": 35}, fail)
    assert engine.layout_snapshot() == previous
    assert (engine._positions == positions).all()
    assert engine._led_ids == live.all_led_ids()
    assert path.read_bytes() == disk
