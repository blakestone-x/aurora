"""Every effect must return one valid RGB triple per LED, with no hardware attached."""
import numpy as np
import pytest

from aurora.effects import EFFECTS, catalog
from aurora.layout import Layout

LED_IDS = list(range(1, 8 * 6 + 1))


@pytest.fixture(scope="module")
def positions():
    layout = Layout.default_from_led_ids(LED_IDS)
    return np.asarray(layout.all_led_positions(), dtype=float)


@pytest.mark.parametrize("name", sorted(EFFECTS))
@pytest.mark.parametrize("t", [0.0, 0.37, 12.5])
def test_effect_renders_rgb_per_led(name, t, positions):
    out = np.asarray(EFFECTS[name]().render(t, positions))
    assert out.shape == (len(positions), 3)
    assert np.isfinite(out).all()
    assert out.min() >= 0
    assert out.max() <= 255


def test_catalog_lists_every_effect():
    assert {e["name"] for e in catalog()} == set(EFFECTS)


def test_layout_round_trip(tmp_path):
    layout = Layout.default_from_led_ids(LED_IDS)
    assert len(layout.all_led_ids()) == len(layout.all_led_positions())
    path = tmp_path / "layout.json"
    layout.save(path)
    assert Layout.load(path).to_dict() == layout.to_dict()
