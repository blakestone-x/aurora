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


def test_comet_trail_follows_the_path_without_lighting_the_background():
    from aurora.layout import CASE

    # Probe the head, two points it just passed, one ahead and a far corner.
    def point(a):
        return [CASE["w"] * (0.5 + 0.35 * np.sin(1.7 * a)),
                CASE["h"] * (0.5 + 0.42 * np.sin(a)),
                CASE["d"] * (0.5 + 0.42 * np.cos(1.3 * a))]

    probes = np.array([point(0), point(-0.5), point(-1), point(0.5), [0, 0, 0]])
    comet = EFFECTS["comet"](radius=60, trail=0)
    head_only = comet.render(0, probes)
    assert head_only.max(axis=1).tolist() == [255, 0, 0, 0, 0]

    previous = 0
    for trail in (0.5, 1):
        comet.set_params({"trail": trail})
        colors = comet.render(0, probes)
        np.testing.assert_array_equal(colors[0], head_only[0])
        _, recent, older, ahead, corner = colors.max(axis=1)
        assert 255 > recent > older > 0
        assert recent > previous
        assert ahead == corner == 0
        previous = recent


def test_default_values_are_selectable_on_each_slider():
    # Range inputs snap to min + n * step, even on initial render.
    for effect in catalog():
        for name, spec in effect["params"].items():
            n = (spec["default"] - spec["min"]) / spec["step"]
            assert n == pytest.approx(round(n)), (effect["name"], name)
