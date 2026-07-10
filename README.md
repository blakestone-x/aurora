# Aurora

3D spatial RGB engine for Corsair iCUE LINK fan walls. Reference rig:
9× iCUE LINK RX RGB fans (8 LEDs each) + iCUE LINK TITAN 360 pump cap
(20 LEDs) — 92 addressable LEDs on one iCUE LINK System Hub. Any
LED-count mix the hub reports is picked up automatically.

Effects are evaluated at each LED's **world position in the case**, so
patterns move through the machine as one volume — waves, plasma, a twin
helix climbing the tower, a comet orbiting the interior — instead of
nine fans playing the same sequence. Images and GIFs project across the
whole wall.

## Run

```powershell
cd aurora
pip install -r requirements.txt
python -m aurora.server
# open http://127.0.0.1:8321
```

Set `AURORA_HOST` (and optionally `AURORA_PORT`) to bind another
interface — e.g. a Tailscale IP so other devices can drive the wall
while the host sits at its console:

```powershell
$env:AURORA_HOST = "100.x.y.z"; python -m aurora.server
```

## Hardware requirements

- iCUE running with the SDK enabled (Settings → SDK → iCUE SDK on;
  this is the default).
- **A local console session.** iCUE's SDK server only runs while the
  Windows session is local and unlocked. Over RDP the hardware link
  drops and Aurora keeps rendering in simulator mode — design remotely,
  play locally. To force hardware on while remote:
  `tscon 1 /dest:console` from an elevated shell (drops your RDP viewer).

## Using it

- **Click a fan** in the 3D view: selects it, and the physical fan
  blinks (LED 0 red, LED 1 green, others white) so you can match screen
  to metal. Set its slot, rotation offset, and flipped flag until the
  twin matches reality.
- **Effects** rail: pick an effect, drag its parameters live.
- **Image / GIF**: drop a file — it's sampled across the fan wall as
  seen from the glass side.
- **F**: show mode (chrome hides, viewport only).
- **Off** effect releases control back to iCUE.

## Layout

`data/layout.json` persists fan slot assignments. Default guess:
3 front intake, 3 top (TITAN radiator), 1 rear, 2 bottom. Fix via the
UI, not the file, so LED world positions stay consistent.

## Architecture

```
aurora/bridge.py   iCUE SDK lifecycle; background reconnect; frame push
aurora/layout.py   case space, slots, per-unit LED world positions
aurora/effects.py  spatial effects (numpy, sampled at LED positions)
aurora/engine.py   30 FPS loop -> hardware + WebSocket preview
aurora/server.py   FastAPI: UI, REST control, WS frames
static/            Three.js digital twin + control rail (no build step)
tools/             probe/write-test/debug-capture scripts from bring-up
```
