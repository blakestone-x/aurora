"""Probe the iCUE SDK: enumerate devices, LED counts, and LED positions."""
import sys
import time
import json

import cuesdk
from cuesdk import CueSdk

# Show what the module exposes so we can adapt if the API differs
print("cuesdk exports:", [n for n in dir(cuesdk) if not n.startswith("_")])

sdk = CueSdk()

state_holder = {"state": None}

def on_state_changed(evt):
    state_holder["state"] = evt.state
    print("session state ->", evt.state, flush=True)

err = sdk.connect(on_state_changed)
print("connect() ->", err)

# Wait up to 15s for a Connected state
deadline = time.time() + 15
connected = False
while time.time() < deadline:
    s = state_holder["state"]
    if s is not None and "Connected" in str(s):
        connected = True
        break
    if s is not None and ("Refused" in str(s) or "Closed" in str(s)):
        break
    time.sleep(0.25)

print("connected:", connected, "final state:", state_holder["state"])
if not connected:
    print("NOT CONNECTED — is the SDK enabled in iCUE settings?")
    sys.exit(2)

details, err = sdk.get_session_details()
print("session details:", details, err)

from cuesdk import CorsairDeviceFilter, CorsairDeviceType

devices, err = sdk.get_devices(
    CorsairDeviceFilter(device_type_mask=CorsairDeviceType.CDT_All))
print("get_devices err:", err)

result = []
for d in devices:
    info, ierr = sdk.get_device_info(d.device_id)
    print("---- device:", d.device_id, ierr)
    print(info)
    entry = {"device_id": str(d.device_id), "info": str(info)}
    try:
        positions, perr = sdk.get_led_positions(d.device_id)
        entry["led_count"] = len(positions) if positions else 0
        if positions:
            entry["leds"] = [
                {"id": str(p.id), "cx": p.cx, "cy": p.cy} for p in positions
            ]
        print("led positions err:", perr, "count:", entry["led_count"])
    except Exception as e:
        entry["led_error"] = repr(e)
        print("led positions exception:", e)
    result.append(entry)

out = sys.argv[1] if len(sys.argv) > 1 else "probe_result.json"
with open(out, "w") as f:
    json.dump(result, f, indent=2)
print("wrote", out)
