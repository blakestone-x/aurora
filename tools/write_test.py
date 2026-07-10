"""Prove end-to-end per-LED control: paint groups, hold, read back, release."""
import colorsys
import json
import time

from cuesdk import (CueSdk, CorsairDeviceFilter, CorsairDeviceType,
                    CorsairError, CorsairLedColor, CorsairAccessLevel)

sdk = CueSdk()
state = {"s": None}
sdk.connect(lambda e: state.__setitem__("s", e.state))
deadline = time.time() + 15
while time.time() < deadline and "Connected" not in str(state["s"]):
    time.sleep(0.2)
assert "Connected" in str(state["s"]), f"no connection: {state['s']}"

devices, err = sdk.get_devices(
    CorsairDeviceFilter(device_type_mask=CorsairDeviceType.CDT_All))
dev = devices[0]
print("device:", dev.device_id)

positions, err = sdk.get_led_positions(dev.device_id)
led_ids = [p.id for p in positions]
print("led count:", len(led_ids), "err:", err)

# Group LEDs by their id block: high bits = group/device on channel
groups = {}
for lid in led_ids:
    groups.setdefault(lid >> 16, []).append(lid)
print("groups (block -> count):",
      {hex(k): len(v) for k, v in sorted(groups.items())})

err = sdk.request_control(dev.device_id, CorsairAccessLevel.CAL_ExclusiveLightingControl)
print("request_control:", err)

# Paint: each group of 8 gets its own hue; pump block gets white
colors = []
sorted_ids = sorted(led_ids)
fan_idx = 0
for block, ids in sorted(groups.items()):
    ids.sort()
    if len(ids) > 10:  # pump block (20 LEDs)
        for lid in ids:
            colors.append(CorsairLedColor(id=lid, r=255, g=255, b=255, a=255))
    else:
        n = max(1, len(ids))
        for j, lid in enumerate(ids):
            h = (fan_idx * 0.11) % 1.0
            r, g, b = [int(c * 255) for c in colorsys.hsv_to_rgb(h, 1.0, 1.0)]
            colors.append(CorsairLedColor(id=lid, r=r, g=g, b=b, a=255))
        fan_idx += 1

err = sdk.set_led_colors(dev.device_id, colors)
print("set_led_colors:", err, "leds painted:", len(colors))

time.sleep(5)  # hold the frame

# Read back
readback, err = sdk.get_led_colors(dev.device_id, [CorsairLedColor(id=i, r=0, g=0, b=0, a=0) for i in sorted_ids[:8]])
print("readback err:", err)
if readback:
    for c in readback[:8]:
        print("  led", c.id, "->", c.r, c.g, c.b)

err = sdk.release_control(dev.device_id)
print("release_control:", err)
print("DONE")
