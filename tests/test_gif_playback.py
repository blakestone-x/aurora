"""Uploaded animations should play from the beginning, independent of uptime."""
from io import BytesIO
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageSequence

from aurora.effects import ImageFrameLimitError, decode_image
from aurora.engine import Engine
from aurora.layout import Layout


def animation():
    frames = [Image.new("RGB", (2, 2), color) for color in ("red", "lime", "blue")]
    buf = BytesIO()
    frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:])
    return buf.getvalue()


def test_gif_starts_at_first_frame_and_wraps_after_upload():
    engine = Engine(SimpleNamespace(), Layout.default_from_led_ids(list(range(1, 9))))
    assert engine.load_image(animation())
    engine.set_params({"fps": 4})

    def pixel(t):
        return engine._effect.render(t, np.zeros((1, 3)))[0].tolist()

    # The upload completed long after the engine started.
    assert pixel(100.0) == [255, 0, 0]
    assert pixel(100.25) == [0, 255, 0]
    assert pixel(100.5) == [0, 0, 255]
    assert pixel(100.75) == [255, 0, 0]
    assert pixel(101.0) == [0, 255, 0]

    assert engine.load_image(animation())
    assert engine.current()["params"]["fps"] == 4
    assert pixel(101.25) == [255, 0, 0]
    assert pixel(101.5) == [0, 255, 0]


def test_image_requires_an_upload_and_survives_effect_switches():
    engine = Engine(SimpleNamespace(), Layout.default_from_led_ids(list(range(1, 9))))
    before = engine.current()
    assert not engine.set_effect("image", {"fps": 5})
    assert engine.current() == before

    assert engine.load_image(animation())
    assert engine.current()["params"]["fps"] == 12  # rejected params didn't stick
    assert engine.set_effect("wavefront")
    assert engine.set_effect("image", {"fps": 5})
    assert engine.current()["params"]["fps"] == 5
    assert engine._effect.render(0, np.zeros((1, 3)))[0].tolist() == [255, 0, 0]


def test_gif_speed_changes_keep_fractional_playback_position():
    engine = Engine(SimpleNamespace(), Layout.default_from_led_ids(list(range(1, 9))))
    assert engine.load_image(animation())
    engine.set_params({"fps": 4})

    def pixel(t):
        return engine._effect.render(t, np.zeros((1, 3)))[0].tolist()

    red, green, blue = [255, 0, 0], [0, 255, 0], [0, 0, 255]
    assert pixel(100) == red
    assert pixel(103.375) == green  # 13.5 frames into playback
    engine.set_params({"fps": 2})
    assert pixel(103.375) == green
    assert pixel(103.5) == green
    assert pixel(103.625) == blue  # remaining half-frame takes 250 ms
    assert engine.set_effect("image", {"fps": 8})
    assert pixel(103.625) == blue
    assert pixel(103.75) == red


def test_upload_mid_fade_sends_first_frame_without_old_effect(monkeypatch):
    frames = []

    def capture(pairs):
        frames.append([rgb for _, rgb in pairs])

    monkeypatch.setattr("aurora.engine._now", lambda: 100.0)
    bridge = SimpleNamespace(push_frame=capture)
    engine = Engine(bridge, Layout.default_from_led_ids(list(range(1, 9))))
    engine._last_frame = np.full((8, 3), (0, 0, 255), dtype=np.uint8)
    engine._fade_dur = 0.4
    assert engine.set_effect("off")

    # A failed upload must leave the existing fade to Off untouched.
    assert not engine.load_image(b"not an image")
    assert engine._fade_snap is not None
    assert engine.load_image(animation())
    monkeypatch.setattr(engine._stop, "is_set", iter([False, True]).__next__)
    engine._run()
    assert frames == [[(255, 0, 0)] * 8]


def test_decoder_stops_before_converting_first_frame_over_limit(monkeypatch):
    data = animation()
    frames_probed = []

    def lazy_frames(_):
        for index in range(3):
            frames_probed.append(index)
            yield Image.new("RGB", (1, 1)) if index < 2 else object()
        raise AssertionError("decoder read past the first excess frame")

    monkeypatch.setattr(ImageSequence, "Iterator", lazy_frames)
    with pytest.raises(ImageFrameLimitError) as error:
        decode_image(data, max_frames=2)
    assert error.value.limit == 2
    assert frames_probed == [0, 1, 2]
