"""Each source pixel covers an equal area of the projected case face."""
import numpy as np
import pytest

from aurora.effects import ImagePanel
from aurora.layout import CASE


@pytest.mark.parametrize("view, axis, span", [("side", 2, "d"), ("front", 0, "w")])
def test_pixel_centers_reach_every_row_and_column(view, axis, span):
    panel = ImagePanel()
    panel.view = view
    frame = np.arange(18, dtype=np.uint8).reshape(2, 3, 3)
    panel.frames = [frame]
    positions = np.zeros((6, 3))
    positions[:, axis] = np.tile([1/6, 1/2, 5/6], 2) * CASE[span]
    positions[:, 1] = np.repeat([0.75, 0.25], 3) * CASE["h"]
    np.testing.assert_array_equal(panel.render(0, positions), frame.reshape(-1, 3))


def test_corners_and_outlying_leds_clamp_to_edge_pixels():
    panel = ImagePanel()
    frame = np.arange(12, dtype=np.uint8).reshape(2, 2, 3)
    panel.frames = [frame]
    positions = np.array([[0, CASE["h"], 0], [0, 0, CASE["d"]],
                          [0, CASE["h"] + 10, -10], [0, -10, CASE["d"] + 10]])
    np.testing.assert_array_equal(panel.render(0, positions), frame[[0, 1, 0, 1], [0, 1, 0, 1]])
