"""Calibration errors must not break the next state read or app launch."""
import json
import math

import pytest

from aurora.layout import InvalidRotation, Layout


def test_load_recovers_only_the_bad_angle(tmp_path):
    path = tmp_path / "layout.json"
    layout = Layout.default_from_led_ids(list(range(1, 17)))
    layout.apply_patch({"uid": "fan-0", "label": "Roof", "flipped": True})
    layout.apply_patch({"uid": "fan-1", "rotation_deg": -22.5})
    data = layout.to_dict()
    data["units"][0]["rotation_deg"] = float("inf")
    path.write_text(json.dumps(data))
    restored = Layout.load(path)
    assert restored.to_dict() == layout.to_dict()
    assert all(math.isfinite(v) for xyz in restored.all_led_positions() for v in xyz)


@pytest.mark.parametrize("angle", [None, "oops"])
def test_invalid_rotation_cannot_commit_a_mount_swap(angle):
    layout = Layout.default_from_led_ids(list(range(1, 17)))
    before = layout.to_dict()
    swap = {"uid": "fan-0", "slot": "top-2", "swapWith": "fan-1"}
    with pytest.raises(InvalidRotation, match="finite number of degrees"):
        layout.apply_patch({**swap, "rotation_deg": angle})
    assert layout.to_dict() == before
    assert layout.apply_patch({**swap, "rotation_deg": "-22.5"})
    first, second = layout.units
    assert (first.slot, second.slot, first.rotation_deg) == ("top-2", "top-1", -22.5)
