"""Spatial effects. Every effect samples a field at each LED's WORLD
position, so patterns move through the case as one volume instead of
per-fan sequences. positions: (n,3) float array in mm; returns (n,3)
uint8 RGB.
"""
from __future__ import annotations

import math

import numpy as np

from .layout import CASE


def _hsv_to_rgb(h, s, v):
    """Vectorized HSV->RGB. h,s,v arrays in [0,1] -> (n,3) uint8."""
    h = np.mod(h, 1.0) * 6.0
    i = np.floor(h).astype(int)
    f = h - i
    p = v * (1 - s)
    q = v * (1 - s * f)
    t = v * (1 - s * (1 - f))
    r = np.choose(i % 6, [v, q, p, p, t, v])
    g = np.choose(i % 6, [t, v, v, q, p, p])
    b = np.choose(i % 6, [p, p, t, v, v, q])
    return (np.stack([r, g, b], axis=1) * 255).astype(np.uint8)


class Effect:
    name = "base"
    label = "Base"
    params: dict = {}   # name -> {min, max, step, default, label}

    def __init__(self, **kwargs):
        self.p = {k: v.get("default") for k, v in self.params.items()}
        self.set_params(kwargs)  # same clamping/coercion as the live path

    def set_params(self, updates: dict):
        for k, v in updates.items():
            if k in self.params:
                spec = self.params[k]
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    continue
                self.p[k] = max(spec["min"], min(spec["max"], v))

    def render(self, t: float, positions: np.ndarray) -> np.ndarray:
        raise NotImplementedError


class Wavefront(Effect):
    """A plane of color sweeping through the case volume."""
    name = "wavefront"
    label = "Wavefront"
    params = {
        "speed":     {"min": 0.05, "max": 3.0, "step": 0.05, "default": 0.6, "label": "Speed"},
        "wavelength": {"min": 100, "max": 1200, "step": 10, "default": 500, "label": "Wavelength (mm)"},
        "angle":     {"min": 0, "max": 360, "step": 5, "default": 60, "label": "Direction (deg)"},
        "pitch":     {"min": -80, "max": 80, "step": 5, "default": 30, "label": "Pitch (deg)"},
        "hue_span":  {"min": 0.1, "max": 1.0, "step": 0.05, "default": 0.7, "label": "Hue span"},
    }

    def render(self, t, positions):
        a = math.radians(self.p["angle"])
        e = math.radians(self.p["pitch"])
        d = np.array([math.cos(a) * math.cos(e), math.sin(e),
                      math.sin(a) * math.cos(e)])
        proj = positions @ d
        phase = proj / self.p["wavelength"] - t * self.p["speed"]
        h = np.mod(phase, 1.0) * self.p["hue_span"]
        return _hsv_to_rgb(h, np.ones_like(h), np.ones_like(h))


class Plasma(Effect):
    """Classic three-source interference plasma, evaluated in 3D."""
    name = "plasma"
    label = "Plasma"
    params = {
        "speed": {"min": 0.05, "max": 3.0, "step": 0.05, "default": 0.5, "label": "Speed"},
        "scale": {"min": 0.5, "max": 6.0, "step": 0.1, "default": 2.0, "label": "Scale"},
        "sat":   {"min": 0.3, "max": 1.0, "step": 0.05, "default": 1.0, "label": "Saturation"},
    }

    def render(self, t, positions):
        s = self.p["scale"] / 400.0
        x, y, z = positions[:, 0] * s, positions[:, 1] * s, positions[:, 2] * s
        tt = t * self.p["speed"]
        v = (np.sin(x * 3.1 + tt) + np.sin((y + z) * 2.3 - tt * 1.3)
             + np.sin(np.sqrt((x - 0.5) ** 2 + y ** 2) * 4.0 + tt * 0.7))
        h = (v + 3.0) / 6.0
        val = 0.75 + 0.25 * np.sin(v * math.pi + tt)
        return _hsv_to_rgb(h, np.full_like(h, self.p["sat"]), val)


class Helix(Effect):
    """Twin glowing strands spiraling up through the case."""
    name = "helix"
    label = "Helix"
    params = {
        "speed":  {"min": 0.05, "max": 3.0, "step": 0.05, "default": 0.8, "label": "Speed"},
        "turns":  {"min": 0.5, "max": 5.0, "step": 0.25, "default": 2.0, "label": "Turns"},
        "width":  {"min": 0.05, "max": 0.6, "step": 0.01, "default": 0.22, "label": "Strand width"},
        "hue":    {"min": 0.0, "max": 1.0, "step": 0.02, "default": 0.52, "label": "Hue A"},
        "hue2":   {"min": 0.0, "max": 1.0, "step": 0.02, "default": 0.86, "label": "Hue B"},
    }

    def render(self, t, positions):
        cx, cz = CASE["w"] / 2, CASE["d"] / 2
        y01 = positions[:, 1] / CASE["h"]
        ang = np.arctan2(positions[:, 2] - cz, positions[:, 0] - cx)
        spiral = y01 * self.p["turns"] * 2 * math.pi - t * self.p["speed"] * 2 * math.pi
        d1 = np.abs(np.mod(ang - spiral + math.pi, 2 * math.pi) - math.pi) / math.pi
        d2 = np.abs(np.mod(ang - spiral, 2 * math.pi) - math.pi) / math.pi
        w = self.p["width"]
        g1 = np.clip(1.0 - d1 / w, 0, 1) ** 2
        g2 = np.clip(1.0 - d2 / w, 0, 1) ** 2
        c1 = _hsv_to_rgb(np.full_like(y01, self.p["hue"]), np.ones_like(y01), g1)
        c2 = _hsv_to_rgb(np.full_like(y01, self.p["hue2"]), np.ones_like(y01), g2)
        return np.clip(c1.astype(int) + c2.astype(int), 0, 255).astype(np.uint8)


class Fire(Effect):
    """Heat rises: hot floor, cooling toward the top, per-LED flicker."""
    name = "fire"
    label = "Fire"
    params = {
        "speed":   {"min": 0.2, "max": 4.0, "step": 0.1, "default": 1.5, "label": "Flicker speed"},
        "cooling": {"min": 0.3, "max": 2.0, "step": 0.05, "default": 1.0, "label": "Cooling"},
    }

    def render(self, t, positions):
        y01 = positions[:, 1] / CASE["h"]
        # cheap value-noise flicker: sum of incommensurate sines per LED
        seed = positions[:, 0] * 0.13 + positions[:, 2] * 0.29
        f = (np.sin(t * self.p["speed"] * 5.1 + seed)
             + np.sin(t * self.p["speed"] * 8.7 + seed * 1.7)) * 0.25 + 0.5
        heat = np.clip((1.0 - y01 * self.p["cooling"]) * (0.7 + 0.5 * f), 0, 1)
        h = heat * 0.11              # black->red->orange->yellow
        v = np.clip(heat * 1.6, 0, 1)
        s = np.clip(1.25 - heat * 0.45, 0, 1)
        return _hsv_to_rgb(h, s, v)


class Comet(Effect):
    """A bright point orbiting the case volume with a fading tail."""
    name = "comet"
    label = "Comet"
    params = {
        "speed":  {"min": 0.05, "max": 2.0, "step": 0.05, "default": 0.35, "label": "Speed"},
        "radius": {"min": 60, "max": 400, "step": 10, "default": 190, "label": "Glow radius (mm)"},
        "hue":    {"min": 0.0, "max": 1.0, "step": 0.02, "default": 0.58, "label": "Hue"},
        "trail":  {"min": 0.0, "max": 1.0, "step": 0.05, "default": 0.55, "label": "Trail"},
    }

    def render(self, t, positions):
        w, h_, d = CASE["w"], CASE["h"], CASE["d"]
        tt = t * self.p["speed"] * 2 * math.pi
        # Sample the path behind the head in phase, not wall-clock frames.
        # The tail stays the same length at any render rate or speed.
        trail = self.p["trail"]
        age = np.linspace(0, 1, 33) if trail else np.zeros(1)
        phase = tt - age * (math.pi / 2)
        path = np.column_stack([
            w / 2 + 0.35 * w * np.sin(phase * 1.7),
            h_ / 2 + 0.42 * h_ * np.sin(phase),
            d / 2 + 0.42 * d * np.cos(phase * 1.3),
        ])
        dist = np.linalg.norm(positions[:, None, :] - path, axis=2)
        samples = np.clip(1.0 - dist / self.p["radius"], 0, 1) ** 1.5
        # Keep the head at full intensity; overlapping samples should not
        # stack into bright spots where the comet turns back on itself.
        samples[:, 1:] *= trail * (1 - age[1:])
        glow = samples.max(axis=1)
        hue = np.full_like(glow, self.p["hue"]) + glow * 0.08
        return _hsv_to_rgb(hue, 1.0 - glow * 0.6, glow)


class Breathe(Effect):
    """Whole-case slow breathing in a single hue."""
    name = "breathe"
    label = "Breathe"
    params = {
        "speed": {"min": 0.05, "max": 1.5, "step": 0.05, "default": 0.25, "label": "Speed"},
        "hue":   {"min": 0.0, "max": 1.0, "step": 0.02, "default": 0.52, "label": "Hue"},
        "floor": {"min": 0.0, "max": 0.6, "step": 0.01, "default": 0.08, "label": "Min brightness"},
    }

    def render(self, t, positions):
        n = positions.shape[0]
        v = self.p["floor"] + (1 - self.p["floor"]) * \
            (0.5 - 0.5 * math.cos(t * self.p["speed"] * 2 * math.pi))
        h = np.full(n, self.p["hue"])
        return _hsv_to_rgb(h, np.ones(n), np.full(n, v))


class ImagePanel(Effect):
    """Project an image (or animated GIF) onto the fan wall.

    LEDs sample the image by their (z, y) position — the case as seen
    from the glass side. view='front' uses (x, y) instead.
    """
    name = "image"
    label = "Image / GIF"
    params = {
        "fps":        {"min": 1, "max": 30, "step": 1, "default": 12, "label": "GIF fps"},
        "brightness": {"min": 0.1, "max": 1.0, "step": 0.05, "default": 1.0, "label": "Brightness"},
    }

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.frames: list[np.ndarray] = []   # each (H, W, 3) uint8
        self.view = "side"
        self._anchor_time: float | None = None
        self._anchor_frame = 0.0
        self._playback_fps = self.p["fps"]

    def render(self, t, positions):
        n = positions.shape[0]
        if not self.frames:
            return np.zeros((n, 3), dtype=np.uint8)
        # t is engine uptime. Anchor each upload to its first rendered frame,
        # not the time the server started (or the upload began decoding).
        fps = self.p["fps"]
        if self._anchor_time is None:
            self._anchor_time = t
        position = self._anchor_frame + (t - self._anchor_time) * self._playback_fps
        if fps != self._playback_fps:
            # Change speed from this render onward, keeping even the fraction
            # of the current frame already played at the previous speed.
            self._anchor_frame = position % len(self.frames)
            self._anchor_time = t
            self._playback_fps = fps
        frame = self.frames[int(position) % len(self.frames)]
        fh, fw = frame.shape[:2]
        if self.view == "front":
            u = positions[:, 0] / CASE["w"]
        else:
            u = positions[:, 2] / CASE["d"]  # front panel (z+) = image right
        v = 1.0 - positions[:, 1] / CASE["h"]       # top of case = top of image
        # Each pixel covers 1/width by 1/height of the wall. Scaling by
        # size - 1 before truncation would reserve the final row and
        # column for LEDs exactly on the case boundary or beyond it.
        xi = np.clip((u * fw).astype(int), 0, fw - 1)
        yi = np.clip((v * fh).astype(int), 0, fh - 1)
        out = frame[yi, xi].astype(float) * self.p["brightness"]
        return out.astype(np.uint8)


class Off(Effect):
    name = "off"
    label = "Off (release to iCUE)"
    params = {}

    def render(self, t, positions):
        return np.zeros((positions.shape[0], 3), dtype=np.uint8)


class ImageFrameLimitError(ValueError):
    def __init__(self, limit: int):
        self.limit = limit
        super().__init__(f"image exceeds {limit} frames")


def decode_image(data: bytes, max_dim: int = 128,
                 max_frames: int = 240) -> list[np.ndarray]:
    """Decode an image/GIF to downscaled RGB frames. We only ever sample
    ~a hundred LED positions, so full resolution is wasted memory.
    Reject an oversized animation rather than looping an incomplete prefix."""
    from io import BytesIO
    from PIL import Image, ImageOps, ImageSequence
    img = Image.open(BytesIO(data))
    frames = []
    for index, frame in enumerate(ImageSequence.Iterator(img)):
        # Probe only one frame past the limit; n_frames can scan the entire
        # file for lazy formats like GIF. Do not convert the extra frame.
        if index >= max_frames:
            raise ImageFrameLimitError(max_frames)
        # LEDs have no background layer. Composite before resizing so hidden
        # colors in transparent pixels cannot bleed into neighboring LEDs.
        if "A" in frame.getbands() or "transparency" in frame.info:
            rgba = frame.convert("RGBA")
            f = Image.new("RGB", frame.size, "black")
            f.paste(rgba, mask=rgba)
        else:
            f = frame.convert("RGB")
        f.thumbnail((max_dim, max_dim))
        if img.format in ("JPEG", "PNG", "WEBP"):
            # Compositing onto a new black canvas drops the source metadata.
            if "exif" in frame.info:
                f.info["exif"] = frame.info["exif"]
            # Phone cameras often store portrait photos sideways. Rotate or
            # mirror the small thumbnail, not another full-size camera image.
            f = ImageOps.exif_transpose(f)
        frames.append(np.asarray(f))
    return frames


EFFECTS = {e.name: e for e in
           [Wavefront, Plasma, Helix, Fire, Comet, Breathe, ImagePanel, Off]}


def catalog() -> list[dict]:
    return [{"name": cls.name, "label": cls.label, "params": cls.params}
            for cls in EFFECTS.values()]
