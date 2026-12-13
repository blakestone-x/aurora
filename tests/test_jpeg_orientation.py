"""Camera orientation applies before a JPEG is projected onto the wall."""
from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from aurora.effects import decode_image


@pytest.mark.parametrize("orientation, transform", [
    (2, np.fliplr),  # mirror horizontally
    (3, lambda pixels: np.rot90(pixels, 2)),
    (6, lambda pixels: np.rot90(pixels, -1)),  # portrait, clockwise
    (8, np.rot90),  # portrait, counterclockwise
])
def test_jpeg_orientation_matches_camera_display(orientation, transform):
    image = Image.new("RGB", (320, 160), "red")
    image.paste("blue", (160, 0, 320, 160))
    image.paste("lime", (0, 0, 80, 80))

    def decoded(tag=None):
        exif = Image.Exif()
        if tag is not None:
            exif[274] = tag
        buf = BytesIO()
        image.save(buf, format="JPEG", exif=exif)
        frame, = decode_image(buf.getvalue())
        return frame

    original = decoded()
    assert original.shape == (64, 128, 3)
    np.testing.assert_array_equal(decoded(orientation), transform(original))
