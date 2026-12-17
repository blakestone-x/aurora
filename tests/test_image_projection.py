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


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
def test_oriented_upload_projects_top_to_bottom(fmt, mode):
    from io import BytesIO
    from types import SimpleNamespace

    from PIL import Image, features

    from aurora.engine import Engine
    from aurora.layout import Layout

    if fmt == "WEBP" and not features.check("webp"):
        pytest.skip("Pillow built without WebP")
    # The left half becomes the top under EXIF orientation 6. Transparent
    # pixels must stay dark even though their stored color is red.
    image = Image.new(mode, (4, 2), "blue")
    alpha = mode == "RGBA"
    image.paste((255, 0, 0, 0) if alpha else "red", (0, 0, 2, 2))
    exif = Image.Exif()
    exif[274] = 6
    buf = BytesIO()
    image.save(buf, format=fmt, lossless=True, exif=exif)

    engine = Engine(SimpleNamespace(), Layout.default_from_led_ids(list(range(1, 9))))
    assert engine.load_image(buf.getvalue())
    positions = np.array([[0, CASE["h"], 0], [0, CASE["h"], CASE["d"]],
                          [0, 0, 0], [0, 0, CASE["d"]]])
    top = [0, 0, 0] if alpha else [255, 0, 0]
    assert engine._effect.render(0, positions).tolist() == [top, top, [0, 0, 255], [0, 0, 255]]
