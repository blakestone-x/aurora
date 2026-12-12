"""Transparent artwork should leave LEDs dark, not expose hidden RGB values."""
from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from aurora.effects import decode_image


def test_png_alpha_is_composited_before_downsampling():
    image = Image.new("RGBA", (3, 1))
    image.putdata([(255, 0, 0, 0), (0, 255, 0, 128), (0, 0, 255, 255)])
    buf = BytesIO()
    image.save(buf, format="PNG")

    frame, = decode_image(buf.getvalue())
    assert frame.tolist() == [[[0, 0, 0], [0, 128, 0], [0, 0, 255]]]
    tiny, = decode_image(buf.getvalue(), max_dim=1)
    assert tiny[0, 0, 0] == 0


@pytest.mark.parametrize("fmt", ["GIF", "PNG"])
def test_palette_transparency_uses_black_even_with_a_bright_palette_entry(fmt):
    image = Image.new("P", (2, 1))
    image.putpalette([255, 0, 255, 255, 255, 0])
    image.putdata([0, 1])
    buf = BytesIO()
    image.save(buf, format=fmt, transparency=0)

    frame, = decode_image(buf.getvalue())
    assert frame.dtype == np.uint8
    assert frame.tolist() == [[[0, 0, 0], [255, 255, 0]]]
