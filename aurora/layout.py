"""Fan/pump layout model: where every LED lives in case space (millimeters).

Coordinate system (right-handed, case seen from the glass side):
  x: case width,  0 = motherboard side wall, + toward glass
  y: case height, 0 = floor, + up
  z: case depth,  0 = rear panel, + toward front panel

RX RGB fans expose 8 LEDs arranged as a ring in the hub. The TITAN 360
pump cap exposes 20 LEDs as a ring. Exact angular index-0 position is not
documented, so every unit carries a rotation offset (degrees) and a
"flipped" flag that the identify mode lets you calibrate visually.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, asdict
from pathlib import Path

FAN_LED_COUNT = 8
FAN_RING_RADIUS = 17.0   # mm, RX hub LED ring
PUMP_LED_COUNT = 20
PUMP_RING_RADIUS = 26.0  # mm, TITAN cap ring

# Dual-chamber cube (Corsair FRAME-style, owner's rig photos + orientation
# notes, 2026-07-10). Viewed through the long glass face:
#   x = short horizontal (glass at x+, motherboard wall at x0)
#   y = height
#   z = long horizontal (RIGHT short end at z+)
# Roof radiator and floor-deck fan rows sit over the MAIN chamber — the
# front two-thirds of the length nearest the right end (the back third,
# low z, is the PSU chamber). The third triplet is a vertical column on
# the RIGHT SHORT END face, facing outward. No fans on the long back wall.
CASE = {"w": 300.0, "h": 500.0, "d": 520.0}

# Mounting slots: name -> (position, normal) in case space
SLOTS = {
    "top-1":  ((150.0, 480.0, 235.0), (0.0, -1.0, 0.0)),   # rad, inner-most
    "top-2":  ((150.0, 480.0, 360.0), (0.0, -1.0, 0.0)),
    "top-3":  ((150.0, 480.0, 485.0), (0.0, -1.0, 0.0)),   # rad, right-most
    "deck-1": ((150.0, 25.0, 235.0),  (0.0, 1.0, 0.0)),    # floor, inner-most
    "deck-2": ((150.0, 25.0, 360.0),  (0.0, 1.0, 0.0)),
    "deck-3": ((150.0, 25.0, 485.0),  (0.0, 1.0, 0.0)),    # floor, right-most
    "wall-1": ((150.0, 130.0, 495.0), (0.0, 0.0, 1.0)),    # right-end column, low
    "wall-2": ((150.0, 255.0, 495.0), (0.0, 0.0, 1.0)),
    "wall-3": ((150.0, 380.0, 495.0), (0.0, 0.0, 1.0)),    # right-end column, high
    "pump":   ((55.0, 320.0, 330.0),  (1.0, 0.0, 0.0)),    # CPU block on the board
}

# LINK hub port-order guess: rad fans ship pre-chained to the TITAN, so the
# first block is usually the roof; identify-blink calibration fixes the rest.
DEFAULT_FAN_SLOTS = [
    "top-1", "top-2", "top-3",
    "deck-1", "deck-2", "deck-3",
    "wall-1", "wall-2", "wall-3",
]


class InvalidRotation(ValueError):
    """A non-finite angle breaks geometry and JSON state responses."""


def _rotation(value: object) -> float:
    try:
        if not isinstance(value, bool):
            angle = float(value)
            if math.isfinite(angle):
                return angle
    except (TypeError, ValueError, OverflowError):
        pass
    raise InvalidRotation("Rotation must be a finite number of degrees.")


@dataclass
class Unit:
    """One physical lighting unit (fan or pump) bound to a block of LED ids."""
    uid: str                  # "fan-0".."fan-8" or "pump"
    kind: str                 # "fan" | "pump"
    slot: str
    led_ids: list[int] = field(default_factory=list)
    rotation_deg: float = 0.0
    flipped: bool = False
    label: str = ""

    @property
    def led_count(self) -> int:
        return len(self.led_ids)

    def geometry(self):
        pos, normal = SLOTS[self.slot]
        return pos, normal

    def led_world_positions(self) -> list[tuple[float, float, float]]:
        """World position (mm) of each LED on this unit's ring."""
        pos, normal = self.geometry()
        radius = PUMP_RING_RADIUS if self.kind == "pump" else FAN_RING_RADIUS
        n = self.led_count
        # Build an orthonormal basis (u, v) for the unit's face plane.
        nx, ny, nz = normal
        if abs(ny) < 0.9:
            ux, uy, uz = _cross((nx, ny, nz), (0.0, 1.0, 0.0))
        else:
            ux, uy, uz = _cross((nx, ny, nz), (0.0, 0.0, 1.0))
        ux, uy, uz = _norm((ux, uy, uz))
        vx, vy, vz = _cross((nx, ny, nz), (ux, uy, uz))
        out = []
        direction = -1.0 if self.flipped else 1.0
        for j in range(n):
            a = math.radians(self.rotation_deg) + direction * 2.0 * math.pi * j / n
            cu, cv = radius * math.cos(a), radius * math.sin(a)
            out.append((
                pos[0] + cu * ux + cv * vx,
                pos[1] + cu * uy + cv * vy,
                pos[2] + cu * uz + cv * vz,
            ))
        return out


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _norm(v):
    m = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
    return (v[0] / m, v[1] / m, v[2] / m)


class SlotConflict(ValueError):
    """The requested fan move no longer matches the mounted units."""


class Layout:
    def __init__(self, units: list[Unit]):
        self.units = units

    @classmethod
    def default_from_led_ids(cls, led_ids: list[int]) -> "Layout":
        """Build the default layout from the hub's LED id list.

        `led_ids` must be in the order the hub REPORTS them — that is
        daisy-chain port order, and it is not numerically sorted. Pump
        cap ids sit in the 0xB block; everything else is chunked into
        fans of 8 in reported order.
        """
        pump_ids = [i for i in led_ids if (i >> 16) == 0xB]
        fan_stream = [i for i in led_ids if (i >> 16) != 0xB]
        units: list[Unit] = []
        for k in range(len(fan_stream) // FAN_LED_COUNT):
            block = fan_stream[k * FAN_LED_COUNT:(k + 1) * FAN_LED_COUNT]
            slot = DEFAULT_FAN_SLOTS[k % len(DEFAULT_FAN_SLOTS)]
            units.append(Unit(uid=f"fan-{k}", kind="fan", slot=slot,
                              led_ids=block, label=f"Fan {k + 1}"))
        if pump_ids:
            units.append(Unit(uid="pump", kind="pump", slot="pump",
                              led_ids=pump_ids, label="TITAN pump"))
        return cls(units)

    def rebind_led_ids(self, led_ids: list[int]) -> bool:
        """Reconcile the layout with the ids the hardware actually reports.

        Keep the existing index calibration when the unit mix matches.
        Across count changes, only transfer calibration for exact LED
        blocks: indices can shift when a fan is inserted or removed.
        """
        fresh = Layout.default_from_led_ids(led_ids)
        # Compare in layout order (fans first), not raw hub order (pump first).
        if [(u.kind, u.led_ids) for u in fresh.units] == [
                (u.kind, u.led_ids) for u in self.units]:
            return False

        same_mix = [u.kind for u in fresh.units] == [u.kind for u in self.units]
        by_block = {(u.kind, tuple(u.led_ids)): i for i, u in enumerate(self.units)}
        added = []
        reserved = set()
        for i, new in enumerate(fresh.units):
            index = i if same_mix else by_block.get((new.kind, tuple(new.led_ids)))
            if index is None:
                added.append(new)
                continue
            old = self.units[index]
            new.slot = old.slot
            new.rotation_deg = old.rotation_deg
            new.flipped = old.flipped
            # Keep generated fan numbers aligned to the new chain order.
            if old.kind != "fan" or old.label != f"Fan {index + 1}":
                new.label = old.label
            reserved.add(new.slot)

        # A custom slot can coincide with a new fan's default. Prefer a
        # free location until the nine modeled fan positions are full.
        for unit in added:
            if unit.kind == "fan" and unit.slot in reserved:
                unit.slot = next((s for s in DEFAULT_FAN_SLOTS if s not in reserved),
                                 unit.slot)
            reserved.add(unit.slot)
        self.units = fresh.units
        return True

    # -- flat views used by the engine ------------------------------------
    def all_led_ids(self) -> list[int]:
        out = []
        for u in self.units:
            out.extend(u.led_ids)
        return out

    def all_led_positions(self) -> list[tuple[float, float, float]]:
        out = []
        for u in self.units:
            out.extend(u.led_world_positions())
        return out

    # -- persistence -------------------------------------------------------
    def to_dict(self) -> dict:
        return {"case": CASE, "slots": {k: v for k, v in SLOTS.items()},
                "units": [asdict(u) for u in self.units]}

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2))
        tmp.replace(path)  # atomic: a crash mid-write can't corrupt the file

    @classmethod
    def load(cls, path: Path) -> "Layout":
        data = json.loads(path.read_text())
        entries = data["units"]
        if not isinstance(entries, list) or any(not isinstance(unit, dict) for unit in entries):
            raise ValueError("Layout units must be a list of objects")
        units = [Unit(**{k: v for k, v in u.items() if k != "led_count"})
                 for u in entries]
        # Older versions could persist NaN/Infinity. Recover just that
        # offset without discarding the rest of the calibration.
        for unit in units:
            try:
                unit.rotation_deg = _rotation(unit.rotation_deg)
            except InvalidRotation:
                unit.rotation_deg = 0.0
        return cls(units)

    def apply_patch(self, patch: dict):
        """Apply a unit patch: {uid, slot?, rotation_deg?, flipped?, label?}."""
        for u in self.units:
            if u.uid == patch.get("uid"):
                # Validate before changing either side of a mount swap.
                angle = _rotation(patch["rotation_deg"]) if "rotation_deg" in patch else None
                if "swapWith" in patch:
                    # An explicit null expects a vacant mount. Don't move a
                    # different fan if another controller changed the layout.
                    slot = patch.get("slot")
                    occupants = [v for v in self.units if v is not u and v.slot == slot]
                    expected = patch["swapWith"]
                    vacant = not occupants and expected is None
                    can_swap = (len(occupants) == 1 and occupants[0].uid == expected
                                and occupants[0].kind == "fan" and u.slot in DEFAULT_FAN_SLOTS)
                    if (u.kind != "fan" or slot not in DEFAULT_FAN_SLOTS
                            or not (vacant or can_swap)):
                        raise SlotConflict("Fan mounts changed. Check the layout and retry.")
                    if can_swap:
                        occupants[0].slot = u.slot
                if patch.get("slot") in SLOTS:
                    u.slot = patch["slot"]
                if angle is not None:
                    u.rotation_deg = angle
                if "flipped" in patch:
                    u.flipped = bool(patch["flipped"])
                if "label" in patch:
                    u.label = str(patch["label"])[:40]
                return True
        return False
