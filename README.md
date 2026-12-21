# Aurora

3D spatial RGB engine for Corsair iCUE LINK fan walls. Reference rig:
9× iCUE LINK RX RGB fans (8 LEDs each) + iCUE LINK TITAN 360 pump cap
(20 LEDs), 92 addressable LEDs on one iCUE LINK System Hub. A different
fan count on the hub is picked up automatically (non-pump LEDs are
chunked into 8-LED fan rings).

Effects are evaluated at each LED's **world position in the case**, so
patterns move through the machine as one volume: waves, plasma, a twin
helix climbing the case, a comet orbiting the interior, instead of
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
interface, e.g. a LAN or VPN IP so other devices can drive the wall
while the host sits at its console. On a narrow screen, the units, preview,
and inspector stack vertically:

```powershell
$env:AURORA_HOST = "192.168.1.50"; python -m aurora.server
```

### Preview without touching hardware

For a rehearsal that **stays in the simulator** even if iCUE connects,
start Aurora with `AURORA_SIMULATE=1`. On a machine without the SDK,
install just the preview dependencies:

```powershell
pip install "fastapi>=0.110" "uvicorn[standard]>=0.29" "numpy>=1.26" "pillow>=10.0" "python-multipart>=0.0.9"
$env:AURORA_SIMULATE = "1"
python -m aurora.server
# open http://127.0.0.1:8321
```

On macOS/Linux use `AURORA_SIMULATE=1 python -m aurora.server`.
The console shows **SIMULATOR · preview only** (`bridge.reason` is
`preview_only`). Aurora skips the SDK and hardware checks, starts with
the 92-LED reference rig and saves layout, settings and presets separately
under `data/preview/`. To return to normal operation in PowerShell,
stop the server, run `Remove-Item Env:AURORA_SIMULATE` and restart.

## Hardware requirements

- iCUE running with the SDK enabled (Settings → SDK → iCUE SDK on;
  this is the default).
- **A local console session.** iCUE's SDK server only runs while the
  Windows session is local and unlocked. Over RDP the hardware link
  drops and Aurora keeps rendering in simulator mode: design remotely,
  play locally. To force hardware on while remote:
  `tscon 1 /dest:console` from an elevated shell (drops your RDP viewer).

## Using it

- **Click a fan** in the 3D view: selects it, and the physical fan
  blinks (LED 0 red, LED 1 green, others white) so you can match screen
  to metal. Set its slot, rotation offset, and flipped flag until the
  twin matches reality. Tap **−5°** or **+5°** to nudge ring rotation, or use
  the existing arrow shortcuts. Pick a mount marked **⇄** to exchange slots
  with the indicated fan. Rotation and flip stay with each fan.
  A failed layout save leaves the previous placement and preview in use.
  Retry after fixing storage. Delayed readbacks cannot replace a newer
  layout from the same Aurora process. If the console detects a server
  restart, it keeps the last confirmed layout read-only until you reload.
  Queued rotation edits are not resent after detection; requests already
  sent are not cancelled or undone by this readback boundary.
- **Effects** rail: pick an effect, drag its parameters live.
  Comet’s **Trail** controls the brightness of the fading path behind
  the head. Set it to zero for just the moving point.
- **Image / GIF**: drop a file. It's sampled across the fan wall as
  seen from the glass side. JPEG, PNG, and WebP uploads follow the
  camera’s EXIF orientation.
  Transparent areas stay dark; partial
  opacity dims the color. Each GIF upload starts at frame one and
  loops at the selected GIF fps. Changing speed keeps your place in the loop.
  Animations over 240 frames are rejected without interrupting the current effect.
- **Show Mode**: press **F**, or tap **Enter Show Mode** on a narrow or touch
  screen. Drag to orbit without selecting units or triggering Identify.
  Press **Esc** or tap **Exit Show Mode** to restore the normal console.
- **Stop Calibration** ends Identify and Sweep together, even when one
  hides the other. The current effect keeps playing. Also in Ctrl-K.
- **Off** cancels any active identify blink or sweep and releases control
  back to iCUE after the fade. You can still start a new blink or sweep
  while the show is off.

## HTTP API

All control is REST; the WebSocket is a one-way preview stream.

| Endpoint | Method | Body | Purpose |
|---|---|---|---|
| `/api/state` | GET | — | Full state: `bridge` (incl. `reason`), `engine`, `master`, `effects`, `layout`, `telemetry` |
| `/api/effect/{name}` | POST | optional `{param: value}` | Switch effect (crossfaded, see below). 404 on unknown name. 409 if an image upload is required. 500 with `applied: true` if the effect changed but settings could not be saved for restart |
| `/api/params` | POST | `{param: value}` | Live-update current effect parameters. Optional `?effect=helix` rejects a stale edit with HTTP 409 if another effect is active. |
| `/api/master` | POST | `{brightness?: 0..1, gamma?: 0.5..3}` | Master output stage, applied after effect + overlays; persisted |
| `/api/layout/unit` | POST | `{uid, slot?, swapWith?, rotation_deg?, flipped?, label?}` | Patch a unit; pass `swapWith` as the expected fan UID to exchange mounts or null to require vacancy (409 on conflict). Omit for a direct move. Persists to `data/layout.json` |
| `/api/identify/{uid}` | POST | — | Blink a unit (LED 0 red, LED 1 green) for ~6s |
| `/api/calibration/stop` | POST | — | End both Identify and Sweep without changing the show |
| `/api/sweep` | POST | `{per_unit?: 1..10}` | Light each unit white in chain order |
| `/api/image` | POST | multipart `file` | Upload image/GIF for the `image` effect. 400 on bad data or more than 240 frames (`error: "frame_limit"`) |
| `/api/presets` | GET | — | `{presets: [{name, effect, params, master}]}` |
| `/api/presets` | POST | `{name, createOnly?: boolean}` | Save the current effect + params + master as a preset |
| `/api/presets/{name}/apply` | POST | — | Apply a preset. 404 on unknown name. 409 if an image upload is required |
| `/api/presets/{name}` | DELETE | — | Delete a preset. 404 on unknown name |

**Crossfade:** effect switches blend from the outgoing frame to the new
effect over `AURORA_FADE_MS` (default 400; `0` disables). Switching to
`off` fades to black first, then releases control to iCUE.

**Persistence:** the active effect, its params, and the master stage are
written atomically to `data/settings.json` on every change and restored
on boot. Image brightness and GIF fps stay ready for the next upload
even if you switched effects before quitting. If Image / GIF was active
at shutdown, Aurora starts on Wavefront instead.
Uploaded pixels stay in memory only. Presets live in `data/presets.json`.
Both files are gitignored.

**Preset names** are trimmed and case-sensitive. Use 1–40 ASCII letters,
digits, spaces, underscores, periods or hyphens (not `.` or `..` alone).
The console asks before replacing a saved look. Cancel to keep it and
enter a different name. API clients can send `"createOnly": true` to receive
HTTP 409 without writing if the name exists. Omitting it still updates
an existing preset. Invalid names return HTTP 400
without changing any preset, rather than silently removing characters.

If Aurora cannot read the preset file (for example, truncated JSON), preset
requests return HTTP 503 instead of replacing your library on the next save.
Back up the damaged file, check permissions or restore a known-good copy,
then select **Retry preset list** without reloading the console. A malformed
list response also offers Retry and does not disable the rest of the console
or expose a partially loaded preset list. Preview mode
uses `data/preview/presets.json`.

**Image presets** save settings, not the uploaded file. They use the latest
image or GIF in this server session. After a restart, upload the file again
before applying the preset. Until then, choosing Image / GIF or applying
an image preset leaves the current effect and master controls unchanged.

**Telemetry** (`/api/state.telemetry` and the WS meta message):
rolling `fps`, `frame_ms` (mean) + `frame_ms_p95`, `frames_pushed`
(render-loop frames produced), `frames_dropped` (frame overruns:
render work exceeded the 33.3ms budget), `uptime_s`.

**Bridge diagnostics:** when disconnected, `bridge.reason` names why:
`sdk_not_listening` (iCUE runs but its SDK pipe is absent, the classic
RDP / locked-session signature), `icue_not_running`, or `no_device`
(SDK reachable, no device bound). `null` when connected. The check is
cached (~5s) off the render path.

### WebSocket `/ws`

The preview uses a WebSocket on the page's host and port (`ws://` for HTTP,
`wss://` for HTTPS). If an HTTPS reverse proxy serves Aurora, it must forward
WebSocket upgrades for `/ws` as well as normal HTTP requests.

Server-to-client only; clients send nothing.

- **Binary, ~30 Hz:** raw `Uint8` RGB bytes, length `led_count * 3`,
  one triplet per LED, in layout unit order.
- **Text, 1 Hz + immediately on change (and once on subscribe):**

```json
{"type":"meta","overlay":null,"mode":null,"effect":"wavefront",
 "params":{"speed":0.6},"master":{"brightness":1.0,"gamma":1.0},
 "bridge":{"state":"disconnected","reason":"sdk_not_listening",
           "device":null,"led_count":0},
 "telemetry":{"fps":30.0,"frame_ms":1.2,"frame_ms_p95":2.0,
              "frames_pushed":900,"frames_dropped":0,"uptime_s":30.0},
 "led_count":92}
```

## Layout

`data/layout.json` persists fan slot assignments. The first launch creates a
default layout when there is no file. Aurora does not replace an unreadable
saved layout. Restore a valid backup and restart before using hardware mode.
If `data/preview/layout.json` is unreadable, the simulator shows its default
layout without allowing mount, flip, or rotation changes until you repair the
file and restart.

Default guess:
3 top (TITAN radiator), 3 floor deck, 3 on the right-end wall column.
Fix via the UI, not the file, so LED world positions stay consistent.

On reconnect, Aurora keeps calibration by chain position when the unit
mix is unchanged. If you add or remove a fan or pump, calibration follows
matching LED blocks. Hub IDs are not serial numbers: after rewiring, click
each fan to verify its location and recalibrate any remapped units.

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
