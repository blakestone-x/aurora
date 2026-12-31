// AURORA console — entry point. Wires viewport, tree, inspector, meter bridge,
// command palette, keyboard map, toasts, WS stream.
import * as THREE from 'three';
import { createViewport, buildEnvironment } from './js/scene.js';
import {
  buildUnits, applyFrame, unitMeanColor, setHover, setSelected,
  getEntry, getPickMeshes,
} from './js/units.js';
import { createRig } from './js/camera.js';
import { connectWS } from './js/ws.js';
import { createBridge } from './js/bridge.js';
import { createPalette, createKeysOverlay } from './js/palette.js';
import { masterControls } from './js/master.js';
import { layoutReadbacks } from './js/layout-readback.js';
import { saveLook, validPresetList } from './js/presets.js';
import { toast } from './js/toast.js';
import * as ui from './js/ui.js';

const $ = (s) => document.querySelector(s);
const reducedMotion = () =>
  matchMedia('(prefers-reduced-motion: reduce)').matches;

// ---------------------------------------------------------------- state
let state = null;         // /api/state payload
let confirmedLayoutKey = null; // excludes optimistic rotation drafts
const layoutReads = layoutReadbacks();
const layoutWarning = $('#layout-warning');
let presets = [];         // /api/presets payload
let selectedUid = null;
const pendingRotations = new Map(); // uid → { angle, timer }
const rotationInFlight = new Map(); // uid → angle
let hoveredUid = null;
let showMode = false;

const canvas = $('#scene');
const vp = createViewport(canvas);
let rig = null;
let bridge = null;

// ---------------------------------------------------------------- REST
async function loadState(build = true, signal, { localEdit, priorState, applyIf } = {}) {
  const r = await fetch('/api/state', { signal });
  if (!r.ok) throw new Error('state unavailable');
  let next = await r.json();
  signal?.throwIfAborted();
  if (applyIf && !applyIf()) return;
  // Recovery must not rewind controls superseded by another action. Its
  // layout is independently ordered by the engine receipt, not response order.
  const layoutDisposition = layoutReads.observe(next.layout_receipt);
  const acceptsLayout = layoutDisposition === 'accept';
  const preserveControls = (priorState && state !== priorState) || (localEdit && !acceptsLayout);
  const restartDetected = layoutDisposition === 'restarted';
  const restart = restartDetected || layoutDisposition === 'restart';
  if (!acceptsLayout) {
    // A stale layout write readback cannot rewind other controls either.
    // An explicit effect/recovery read still handles its own control data.
    next.layout = restartDetected ? JSON.parse(confirmedLayoutKey) : state.layout;
    next.layout_receipt = state.layout_receipt;
    next.layout_editable = restart ? false : state.layout_editable;
  }
  if (restartDetected) {
    for (const pending of pendingRotations.values()) clearTimeout(pending.timer);
    pendingRotations.clear();
    layoutWarning.textContent = 'Aurora restarted. Showing the previous layout read-only. Reload to check the new layout before editing. Queued rotation edits were not resent.';
  }
  if (preserveControls) {
    next = { ...state, layout: next.layout, layout_editable: next.layout_editable,
      layout_receipt: next.layout_receipt };
  }
  const effectChanged = state?.engine.effect !== next.engine.effect;
  const layoutKey = acceptsLayout ? JSON.stringify(next.layout) : confirmedLayoutKey;
  const layoutChanged = layoutKey !== confirmedLayoutKey;
  const mountsChanged = state && (next.layout.units.length !== state.layout.units.length
    || next.layout.units.some((unit, i) => unit.uid !== state.layout.units[i].uid
      || unit.slot !== state.layout.units[i].slot));
  state = next;
  // A different unit can finish saving while a keyboard nudge is pending.
  for (const unit of state.layout.units) {
    const pending = pendingRotations.get(unit.uid);
    if (pending) unit.rotation_deg = pending.angle;
  }
  if (build) {
    buildEnvironment(vp.scene, state.layout.case);
    buildUnits(vp.scene, state.layout);
    rig = createRig(vp.camera, vp.controls, state.layout.case, reducedMotion);
    rig.frameInitial();
    ui.buildTree(state.layout, {
      onHover: (uid) => hoverUnit(uid, 'tree'),
      onSelect: (uid) => selectUnit(uid),
    });
    ui.renderEffects(state, pickEffect);
    ui.renderParams(state, changeParam);
    ui.renderMaster(state.master, master.change, master.isEditing);
    bridge = createBridge($('#bridge-canvas'), state.layout, {
      onHover: (uid) => hoverUnit(uid, 'bridge'),
      onSelect: (uid) => selectUnit(uid),
    });
  } else {
    if (effectChanged) {
      // A later frame with the same effect won't rebuild the UI.
      ui.renderEffects(state, pickEffect);
      ui.renderParams(state, changeParam);
    } else if (priorState && !localEdit && !preserveControls) {
      ui.updateParams(state.engine.params);
    }
    // Any readback can discover another controller's layout. Keep the tree,
    // geometry, and inspector in agreement with the state they describe.
    if (restartDetected || layoutChanged || (acceptsLayout && localEdit)) {
      refreshUnitLayout(restartDetected || !localEdit || selectedUid === localEdit.uid
                        || localEdit.mountChanged || mountsChanged);
    }
  }
  confirmedLayoutKey = layoutKey;
  layoutWarning.hidden = state.layout_editable !== false;
  ui.setBridgeStatus(state.bridge, totalLeds());
  if (state.telemetry) ui.setTelemetry(state.telemetry);
  if (state.master) ui.updateMaster(state.master);
  return restart ? 'restart' : layoutDisposition;
}

let presetReadGeneration = 0;
const presetRetry = $('#preset-retry');
const presetStatus = $('#preset-status');

async function loadPresets() {
  const generation = ++presetReadGeneration;
  presetStatus.textContent = 'Loading presets…';
  presetRetry.setAttribute('aria-disabled', 'true');
  const result = await withRequestDeadline(async (signal) => {
    const response = await fetch('/api/presets', { signal });
    return { ok: response.ok, body: await response.json() };
  }).catch(() => null);
  // A save or delete can request a newer list while a read is pending.
  if (generation !== presetReadGeneration) return;
  presetRetry.removeAttribute('aria-disabled');
  if (!result?.ok || !validPresetList(result.body?.presets)) {
    presets = [];
    $('#preset-rows').replaceChildren();
    presetStatus.textContent = !result?.ok && typeof result?.body?.error === 'string'
      ? result.body.error : 'Preset list unavailable. Retry to load saved looks.';
    presetRetry.hidden = false;
    return;
  }
  presets = result.body.presets;
  ui.renderPresets(presets, { onApply: applyPreset, onDelete: deletePreset });
  presetStatus.textContent = '';
  if (document.activeElement === presetRetry) {
    ($('#preset-rows .preset-apply') ?? $('#preset-name')).focus({ preventScroll: true });
  }
  presetRetry.hidden = true;
}

presetRetry.onclick = () => {
  if (presetRetry.getAttribute('aria-disabled') !== 'true') void loadPresets();
};

function totalLeds() {
  return state?.layout.units.reduce((a, u) => a + u.led_ids.length, 0) ?? 0;
}

let latestEffectPick = null;
let effectPickRunning = false;

function pickEffect(name) {
  if (latestEffectPick?.name === name) return;
  const label = state.effects.find((effect) => effect.name === name)?.label ?? name;
  latestEffectPick = { name, label };
  if (effectPickRunning) {
    $('#effect-status').textContent = `Next effect: ${label}. Waiting for the earlier request…`;
  } else {
    void runEffectPicks();
  }
}

async function runEffectPicks() {
  effectPickRunning = true;
  try {
    while (latestEffectPick) {
      const pick = latestEffectPick;
      $('#effect-status').textContent = `Selecting ${pick.label}…`;
      const receipt = await withRequestDeadline(async (signal) => {
        const response = await fetch(`/api/effect/${pick.name}`, { method: 'POST', signal });
        const body = response.ok ? null : await response.json().catch(() => null);
        signal.throwIfAborted();
        return { ok: response.ok, status: response.status, body };
      }).catch(() => null);
      if (!receipt) {
        // A lost response does not tell us whether the first write ran.
        // Do not send a queued pick behind an unresolved earlier change.
        const queued = latestEffectPick !== pick ? '. Queued effect not sent.' : '';
        toast(`could not confirm effect change — check connection${queued}`, 'err');
        return;
      }
      if (latestEffectPick !== pick) continue; // skip the superseded receipt
      const current = () => latestEffectPick === pick;
      await confirmEffectPick(pick.name, receipt, current);
      if (current()) latestEffectPick = null;
    }
  } finally {
    latestEffectPick = null;
    effectPickRunning = false;
    $('#effect-status').textContent = '';
  }
}

async function confirmEffectPick(name, { ok, status, body }, current) {
  let saveWarning = null;
  if (!ok) {
    if (body?.applied !== true) {
      toast(body?.error ?? 'effect unavailable', 'err');
      if (status === 409) drop.focus();
      return;
    }
    // The engine accepted this effect, but the restart settings did not save.
    // Still read the current effect; the user should not have to apply it again.
    saveWarning = body.error ?? 'Effect changed, but Aurora could not save settings for restart.';
  }
  try {
    await withRequestDeadline((signal) => loadState(false, signal, { applyIf: current }));
  } catch {
    if (!current()) return;
    toast(saveWarning ? `${saveWarning} Refresh to update controls.`
                      : 'effect accepted — refresh to update controls', 'err', 'effect-state');
    return;
  }
  if (!current()) return;
  // Off can still be fading. State confirms selection, not an SDK release.
  if (saveWarning) {
    toast(saveWarning, 'err', 'effect-state');
  } else if (name === 'off' && state.engine.effect === 'off') {
    toast(state.bridge.reason === 'preview_only' ? 'preview off' : 'Off selected', 'ok', 'release');
  }
  ui.renderEffects(state, pickEffect);
  ui.renderParams(state, changeParam);
}

// Order this controller's slider writes and preset captures. The server
// still owns current state; this is not an atomic snapshot across clients.
let paramQueue = Promise.resolve();
const pendingParamEdits = new Set();
const unconfirmedParams = new Map(); // effect → fields without a confirmed last write

function changeParam(name, value, effect) {
  const edit = paramQueue.then(() => writeParam(name, value, effect)).catch(() => false).then((confirmed) => {
    if (confirmed === null) return; // effect already changed; the edit was never sent
    const fields = unconfirmedParams.get(effect) ?? new Set();
    if (confirmed) fields.delete(name);
    else fields.add(name);
    if (fields.size) unconfirmedParams.set(effect, fields);
    else unconfirmedParams.delete(effect);
  });
  pendingParamEdits.add(edit);
  paramQueue = edit;
  edit.then(() => pendingParamEdits.delete(edit));
  return edit;
}

async function writeParam(name, value, effect) {
  if (state.engine.effect !== effect) return null;
  state.engine.params[name] = value;
  const r = await fetch(`/api/params?effect=${encodeURIComponent(effect)}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ [name]: value }),
  }).catch(() => null);
  if (r?.status === 409) toast('effect changed, slider edit not applied', 'err');
  else if (!r?.ok) toast('could not confirm effect settings', 'err');
  return r?.ok === true;
}

// master: throttle slider drags and serialize them with preset changes.
const masterStatus = $('#master-status');
const masterRecover = $('#master-recover');
function clearMasterRecovery() {
  if (document.activeElement === masterRecover) $('#master input')?.focus({ preventScroll: true });
  masterRecover.hidden = true;
  masterStatus.textContent = '';
}

const master = masterControls(async (body) => {
  const r = await fetch('/api/master', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error('master update failed');
  const j = await r.json();
  if (state) state.master = j.master;
  ui.updateMaster(j.master);
}, () => {
  masterStatus.textContent = 'Master edit not confirmed. Use current settings instead of retrying this edit.';
  masterRecover.hidden = false;
  toast('master update failed', 'err', 'master');
}, clearMasterRecovery);

masterRecover.onclick = async () => {
  if (masterRecover.getAttribute('aria-disabled') === 'true') return;
  masterRecover.setAttribute('aria-disabled', 'true');
  masterStatus.textContent = 'Checking current master settings…';
  try {
    const checked = await master.useCurrent(() => withRequestDeadline(async (signal) => {
      const response = await fetch('/api/state', { signal });
      if (!response.ok) throw new Error('master settings unavailable');
      const { master: current } = await response.json();
      signal.throwIfAborted();
      if (!Number.isFinite(current?.brightness) || !Number.isFinite(current?.gamma)) {
        throw new Error('master settings unavailable');
      }
      state.master = current;
      ui.updateMaster(current);
    }));
    if (checked) toast('earlier unconfirmed master edit discarded', 'ok', 'master');
  } catch {
    masterStatus.textContent = 'Could not read current master settings. The unconfirmed edit is still available to retry.';
  } finally {
    masterRecover.removeAttribute('aria-disabled');
  }
};

async function patchUnit(patch, uid = selectedUid) {
  if (!uid || state.layout_editable === false) return;
  // A scheduled rotation is now in flight; keep other units’ drafts.
  if (patch.rotation_deg != null) {
    clearTimeout(pendingRotations.get(uid)?.timer);
    pendingRotations.delete(uid);
  }
  const r = await fetch('/api/layout/unit', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ uid, ...patch }),
  }).catch(() => null);
  const uncertain = !r || r.status >= 500;
  // A lost response does not establish whether the server applied the edit.
  // Re-read the layout instead of trusting the optimistic inspector value.
  let layoutDisposition;
  try {
    // An effect pick can finish during this GET without changing the layout
    // revision. Keep its controls even when both reads report the same layout.
    layoutDisposition = await loadState(false, undefined, {
      priorState: state, localEdit: { uid, mountChanged: patch.slot != null },
    });
  } catch {
    if (r?.ok) toast('layout saved — refresh to update preview', 'info', 'layout');
    else if (r?.status === 409) toast('Fan mounts changed. Refresh the preview and retry.', 'err', 'layout');
    else toast(uncertain ? 'could not confirm layout change — refresh to verify'
                         : 'Layout not saved — refresh to update preview', 'err', 'layout');
    return;
  }
  if (layoutDisposition === 'restart') {
    toast(r?.ok ? 'layout saved — reload to verify the new layout'
               : 'could not confirm layout change — reload to verify', r?.ok ? 'info' : 'err', 'layout');
    return;
  }
  if (r?.ok) toast('layout saved', 'ok', 'layout');
  else if (uncertain) toast('could not confirm layout change — showing server layout', 'err', 'layout');
  else toast(r.status === 409 ? 'Fan mounts changed. Check the layout and retry.' : 'Layout not saved', 'err', 'layout');
}

function refreshUnitLayout(refreshSelection) {
  buildUnits(vp.scene, state.layout);
  bridge?.setLayout(state.layout);
  ui.buildTree(state.layout, {
    onHover: (uid) => hoverUnit(uid, 'tree'),
    onSelect: (uid) => selectUnit(uid),
    selectedUid,
  });
  // Keep selection without invoking identify (which sends a control request).
  setSelected(selectedUid);
  if (selectedUid && refreshSelection) renderSelection(selectedUid);
}

async function identify(uid) {
  try {
    const r = await fetch(`/api/identify/${uid}`, { method: 'POST' });
    if (r.ok) return;
  } catch { /* Show the same feedback when the server is unreachable. */ }
  toast(`could not identify ${uid}`, 'err');
}

async function stopCalibration() {
  try {
    const r = await fetch('/api/calibration/stop', { method: 'POST' });
    if (r.ok) return;
  } catch { /* Keep the live overlay visible until the server confirms. */ }
  toast('could not stop calibration', 'err');
}

async function runSweep() {
  try {
    const r = await fetch('/api/sweep', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ per_unit: 3 }),
    });
    if (r.ok) return;
  } catch { /* The request may have been sent even if the reply was lost. */ }
  toast('could not confirm calibration sweep', 'err', 'sweep');
}

// ---------------------------------------------------------------- presets
async function savePreset() {
  const input = $('#preset-name');
  const name = input.value.trim();
  if (!name) { input.focus(); return; }
  // Capture both queues at the click. An edit made after it must go
  // behind the save, rather than slipping into this preset's settings.
  const effect = state.engine.effect;
  const edits = [...pendingParamEdits];
  let blocked = null;
  const saving = master.preset(async () => {
    await Promise.all(edits);
    if (state.engine.effect !== effect) blocked = 'effect changed; check settings and retry';
    else if (unconfirmedParams.has(effect)) blocked = 'effect edit not confirmed; adjust the slider or reload';
    if (blocked) return null;
    return saveLook(name);
  }, { saving: true });
  // A failed master flush may skip the save callback altogether. Keep
  // earlier parameter edits ordered even if that happens.
  paramQueue = Promise.allSettled([paramQueue, saving]).then(() => {});
  const r = await saving;
  if (r === undefined) { input.focus(); input.select(); return; } // declined replacement
  if (!r) {
    toast(`preset not saved — ${blocked ?? 'retry Save'}`, 'err', 'master');
    return;
  }
  if (r.ok) {
    if (input.value.trim() === name) input.value = '';
    toast(`preset saved — ${name}`, 'ok');
    await loadPresets().catch(() => toast('preset list unavailable', 'err'));
  } else {
    const result = await r.json().catch(() => null);
    toast(result?.error ?? 'preset save failed', 'err');
    input.focus();
  }
}

async function applyPreset(name) {
  // Applying a look replaces earlier local slider values. Later edits
  // must wait until both the POST and the matching UI readback finish.
  const beforeApply = paramQueue;
  let accepted = false;
  const applying = master.preset(async () => {
    await beforeApply;
    const response = await fetch(`/api/presets/${encodeURIComponent(name)}/apply`, { method: 'POST' });
    accepted = response.ok;
    return response;
  }, { refresh: async () => {
    await loadState(false);
    // A fresh server value supersedes an unconfirmed earlier edit for
    // the displayed effect. Preserve the DOM and any later slider draft.
    unconfirmedParams.delete(state.engine.effect);
    ui.updateParams(state.engine.params);
  } });
  paramQueue = Promise.allSettled([beforeApply, applying]).then(() => {});
  const r = await applying;
  if (!r) {
    toast(accepted ? 'preset accepted — refresh to update controls'
                   : 'could not confirm preset — check connection', 'err', 'preset-apply');
    return;
  }
  if (!r.ok) {
    const result = await r.json().catch(() => null);
    toast(`${name}: ${result?.error ?? 'preset unavailable'}`, 'err', 'preset-apply');
    if (r.status === 409) drop.focus();
    return;
  }
  toast(`preset applied — ${name}`, 'ok', 'preset-apply');
}

async function deletePreset(name) {
  const r = await fetch(`/api/presets/${encodeURIComponent(name)}`, { method: 'DELETE' })
    .catch(() => null);
  if (!r?.ok) {
    const result = await r?.json().catch(() => null);
    toast(result?.error ?? 'Could not confirm preset deletion.', 'err');
  }
  await loadPresets();
}

$('#preset-save-btn').onclick = savePreset;
$('#preset-name').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') { e.preventDefault(); savePreset(); }
});

// ---------------------------------------------------------------- selection
function hoverUnit(uid, source) {
  if (showMode && uid) return;
  hoveredUid = uid;
  setHover(uid);
  if (source !== 'tree') ui.setTreeHover(uid);
  if (source !== 'bridge') bridge?.setHover(uid);
  canvas.classList.toggle('pick', !!uid && source === '3d');
}

function selectUnit(uid) {
  // Orbiting over a fan or tapping the meter must not blink the hardware.
  if (showMode && uid) return;
  selectedUid = uid;
  setSelected(uid);
  ui.setTreeSelected(uid);
  renderSelection(uid);
  if (uid) identify(uid);
}

function renderSelection(uid) {
  ui.renderUnitEditor(state, uid, {
    onPatch: patchUnit, onIdentify: identify, onRotate: queueUnitRotation, onNudge: nudgeUnit,
  });
  const readout = $('#readout');
  const unit = state.layout.units.find((u) => u.uid === uid);
  if (unit) {
    readout.innerHTML = ui.readoutHTML(unit, state.layout.slots[unit.slot][0]);
    readout.hidden = false;
  } else {
    readout.hidden = true;
  }
}

function updateReadout() {
  if (!selectedUid) return;
  const e = getEntry(selectedUid);
  if (!e) return;
  const p = e.center.clone().add(e.normal.clone().multiplyScalar(40));
  p.project(vp.camera);
  const rect = canvas.getBoundingClientRect();
  const x = (p.x * 0.5 + 0.5) * rect.width;
  const y = (-p.y * 0.5 + 0.5) * rect.height;
  const r = $('#readout');
  const offscreen = p.z < -1 || p.z > 1 || x < 0 || x > rect.width || y < 0 || y > rect.height;
  r.style.visibility = offscreen ? 'hidden' : 'visible';
  if (offscreen) return;

  // Prefer the normal right-hand placement, but flip inward and clamp
  // against the canvas when the selected unit is near an edge.
  const { width, height } = r.getBoundingClientRect();
  const gap = 14;
  const left = x + gap + width > rect.width && x >= rect.width / 2 ? x - gap - width : x + gap;
  const clamp = (v, max) => Math.max(0, Math.min(Math.round(v), Math.floor(max)));
  r.style.left = `${clamp(left, rect.width - width)}px`;
  r.style.top = `${clamp(y - height / 2, rect.height - height)}px`;
}

// ---------------------------------------------------------------- picking
const raycaster = new THREE.Raycaster();
const ndc = new THREE.Vector2();

function rayUid(e) {
  const rect = canvas.getBoundingClientRect();
  ndc.set(
    ((e.clientX - rect.left) / rect.width) * 2 - 1,
    -((e.clientY - rect.top) / rect.height) * 2 + 1);
  raycaster.setFromCamera(ndc, vp.camera);
  const hit = raycaster.intersectObjects(getPickMeshes(), false)[0];
  return hit ? hit.object.userData.uid : null;
}

let rafPick = 0;
let pendingPick = null;
function movedPastClick(pick, event) {
  return Math.hypot(event.clientX - pick.x, event.clientY - pick.y) > 5;
}

canvas.addEventListener('pointermove', (e) => {
  if (pendingPick?.id === e.pointerId && movedPastClick(pendingPick, e)) pendingPick = null;
  if (rafPick) return;
  rafPick = requestAnimationFrame(() => {
    rafPick = 0;
    if (showMode) return;
    const rect = canvas.getBoundingClientRect();
    const cx = e.clientX - rect.left, cy = e.clientY - rect.top;
    const face = vp.cubePick(cx, cy);
    if (face) {
      vp.cubeHover(face === 'none' ? null : face);
      canvas.classList.toggle('pick', face !== 'none');
      if (hoveredUid) hoverUnit(null, '3d');
      return;
    }
    vp.cubeHover(null);
    hoverUnit(rayUid(e), '3d');
  });
});

canvas.addEventListener('pointerdown', (e) => {
  pendingPick = null;
  if (showMode || e.button !== 0 || !e.isPrimary) return;
  const rect = canvas.getBoundingClientRect();
  const face = vp.cubePick(e.clientX - rect.left, e.clientY - rect.top);
  if (face) {
    e.stopImmediatePropagation();
    if (face !== 'none') {
      rig.flyTo(face);
      syncPresetButtons(face);
    }
    return;
  }
  const uid = rayUid(e);
  if (uid) pendingPick = { uid, id: e.pointerId, x: e.clientX, y: e.clientY };
}, true);

// Orbit starts over pickable meshes too. Identify only after a click, not
// on press or after a drag that happens to return to its starting point.
canvas.addEventListener('pointerup', (e) => {
  const pick = pendingPick;
  if (!pick || e.pointerId !== pick.id) return;
  pendingPick = null;
  if (!showMode && e.button === 0 && !movedPastClick(pick, e)) selectUnit(pick.uid);
}, true);

function cancelCanvasPick(e) {
  if (pendingPick?.id === e.pointerId) pendingPick = null;
}
canvas.addEventListener('pointercancel', cancelCanvasPick);
canvas.addEventListener('lostpointercapture', cancelCanvasPick);
canvas.addEventListener('pointerleave', () => hoverUnit(null, '3d'));

// ---------------------------------------------------------------- camera presets
function syncPresetButtons(name) {
  document.querySelectorAll('#cam-presets button').forEach((b) =>
    b.classList.toggle('active', b.dataset.view === name));
}
document.querySelectorAll('#cam-presets button').forEach((b) => {
  b.addEventListener('click', () => {
    rig.flyTo(b.dataset.view);
    syncPresetButtons(b.dataset.view);
  });
});

// ---------------------------------------------------------------- image upload
const fileInput = $('#file');
const drop = $('#drop');
const dropStatus = $('#drop-status');
fileInput.onchange = () => fileInput.files[0] && sendImage(fileInput.files[0]);
drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
drop.ondragleave = () => drop.classList.remove('over');
drop.ondrop = (e) => {
  e.preventDefault();
  drop.classList.remove('over');
  if (e.dataTransfer.files[0]) sendImage(e.dataTransfer.files[0]);
};
drop.onclick = () => { if (!fileInput.disabled) fileInput.click(); };

const DROP_DEFAULT = dropStatus.textContent;
const IMAGE_UPLOAD_TIMEOUT_MS = 30_000;
let dropErrTimer = 0;
function uploadError(reason) {
  drop.classList.add('err');
  dropStatus.textContent = reason;
  toast(reason, 'err');
  dropErrTimer = setTimeout(() => {
    drop.classList.remove('err');
    dropStatus.textContent = DROP_DEFAULT;
  }, 4000);
}

async function readAfterUpload() {
  const priorState = state;
  const controlsKey = () => JSON.stringify([state.engine.effect, state.engine.params, state.master]);
  const priorControls = controlsKey();
  try {
    // Superseded by a newer full readback or a visible control change.
    await withRequestDeadline((signal) => loadState(false, signal, {
      priorState, applyIf: () => controlsKey() === priorControls,
    }));
    return true;
  } catch {
    return false;
  }
}

async function sendImage(file) {
  // A drop can still arrive while the picker is disabled. Don't let two
  // uploads race to replace the same panel.
  if (fileInput.disabled) {
    toast('image upload already in progress', 'info', 'upload');
    return;
  }
  fileInput.value = ''; // allow retrying the same file
  fileInput.disabled = true;
  drop.setAttribute('aria-disabled', 'true');
  clearTimeout(dropErrTimer);
  drop.classList.remove('err');
  dropStatus.textContent = 'uploading — ' + file.name;
  try {
    const fd = new FormData();
    fd.append('file', file);
    const receipt = await withRequestDeadline(async (signal) => {
      const response = await fetch('/api/image', { method: 'POST', body: fd, signal });
      const error = response.status === 400 ? await response.json().catch(() => null) : null;
      signal.throwIfAborted();
      return { ok: response.ok, status: response.status, error };
    }, undefined, IMAGE_UPLOAD_TIMEOUT_MS).catch(() => null);
    if (!receipt || receipt.status >= 500) {
      // The server may have accepted the bytes before the response was lost.
      // Read what it reports now, never retry the upload automatically.
      dropStatus.textContent = 'upload not confirmed — checking current effect…';
      const checked = await readAfterUpload();
      return uploadError(checked ? 'could not confirm upload — check the current effect before retrying'
                                 : 'could not confirm upload — refresh to verify the current effect');
    }
    if (!receipt.ok) {
      if (receipt.status === 400) {
        const failure = receipt.error;
        if (failure?.error === 'frame_limit' && Number.isSafeInteger(failure.limit) && failure.limit > 0) {
          return uploadError(`animation has too many frames (max ${failure.limit}) — shorten it and retry`);
        }
        return uploadError('could not decode that file — PNG, JPG or GIF');
      }
      return uploadError(`upload failed (HTTP ${receipt.status})`);
    }
    dropStatus.textContent = 'image loaded — updating controls…';
    if (!await readAfterUpload()) {
      return uploadError('image loaded — refresh to update controls');
    }
    dropStatus.textContent = DROP_DEFAULT;
    toast(`image loaded — ${file.name}`, 'ok');
  } finally {
    fileInput.disabled = false;
    drop.removeAttribute('aria-disabled');
  }
}

$('#sweep-btn').onclick = runSweep;
$('#stop-calibration-btn').onclick = stopCalibration;

// ---------------------------------------------------------------- show mode
let showTimer = 0;
const enterShow = $('#show-enter');
const exitShow = $('#show-exit');
enterShow.onclick = () => setShowMode(true, true);
exitShow.onclick = () => setShowMode(false, true);

function setShowMode(on, moveFocus = false) {
  if (on === showMode) return;
  const restoreEntry = !on && document.activeElement === exitShow;
  pendingPick = null;
  showMode = on;
  exitShow.hidden = !on;
  const shell = $('#shell');
  clearTimeout(showTimer);
  if (on) {
    hoverUnit(null, '3d');
    selectUnit(null);   // wallboard view: no selection tint or readout card
    shell.classList.add('show-fade');
    const commit = () => { shell.classList.add('show-mode'); resize(); };
    if (reducedMotion()) commit();
    else showTimer = setTimeout(commit, 250);
    vp.setGizmos(false);
    vp.controls.autoRotate = !reducedMotion();
    vp.controls.autoRotateSpeed = 1.5; // ≈40 s per revolution
  } else {
    shell.classList.remove('show-mode', 'show-fade');
    vp.setGizmos(true);
    vp.controls.autoRotate = false;
    $('#show-chip').classList.remove('on');
    resize();
  }
  if (moveFocus || restoreEntry) (on ? exitShow : enterShow).focus({ preventScroll: true });
}

let chipTimer = 0;
addEventListener('pointermove', () => {
  if (!showMode) return;
  const chip = $('#show-chip');
  chip.hidden = false;
  chip.classList.add('on');
  clearTimeout(chipTimer);
  chipTimer = setTimeout(() => chip.classList.remove('on'), 2000);
});

// ---------------------------------------------------------------- palette
function paletteActions() {
  const a = [];
  for (const fx of state?.effects ?? []) {
    a.push({ label: `effect: ${fx.label}`, k: 'effect', run: () => pickEffect(fx.name) });
  }
  for (const p of presets) {
    a.push({ label: `apply preset: ${p.name}`, k: 'preset', run: () => applyPreset(p.name) });
  }
  a.push({
    label: 'save preset: current look…', k: 'preset',
    run: () => { setShowMode(false); $('#preset-name').focus(); },
  });
  for (const v of ['iso', 'front', 'side', 'top', 'deck']) {
    a.push({
      label: `camera: ${v.toUpperCase()}`, k: 'camera',
      run: () => { rig.flyTo(v); syncPresetButtons(v); },
    });
  }
  for (const u of state?.layout.units ?? []) {
    a.push({ label: `identify: ${u.uid} (${u.slot})`, k: 'identify', run: () => identify(u.uid) });
  }
  a.push({ label: 'calibration: run sweep', k: 'calibrate', run: runSweep });
  a.push({ label: 'stop calibration: identify and sweep', k: 'calibrate', run: stopCalibration });
  a.push({ label: 'view: toggle show mode', k: 'view', run: () => setShowMode(!showMode) });
  for (const pct of [25, 50, 75, 100]) {
    a.push({
      label: `master: brightness ${pct} %`, k: 'master',
      run: () => master.flush({ brightness: pct / 100 }),
    });
  }
  return a;
}

const palette = createPalette(paletteActions);
const keys = createKeysOverlay();

function queueUnitRotation(uid, angle) {
  if (state.layout_editable === false) return;
  const unit = state.layout.units.find((u) => u.uid === uid);
  if (!unit) return;
  // Coalesce typed edits and nudges for this unit into the same save.
  unit.rotation_deg = angle;
  clearTimeout(pendingRotations.get(uid)?.timer);
  const timer = setTimeout(() => flushUnitRotation(uid), 180);
  pendingRotations.set(uid, { angle, timer });
}

async function flushUnitRotation(uid) {
  const pending = pendingRotations.get(uid);
  if (!pending) return;
  pending.timer = null;
  if (rotationInFlight.has(uid)) return;
  rotationInFlight.set(uid, pending.angle);
  try {
    await patchUnit({ rotation_deg: pending.angle }, uid);
  } finally {
    rotationInFlight.delete(uid);
    // A newer draft may have finished debouncing during the first save.
    if (pendingRotations.get(uid)?.timer === null) await flushUnitRotation(uid);
  }
}

function nudgeUnit(uid, delta) {
  const unit = state.layout.units.find((u) => u.uid === uid);
  if (!unit) return;
  const base = pendingRotations.get(uid)?.angle ?? rotationInFlight.get(uid) ?? unit.rotation_deg;
  queueUnitRotation(uid, ((base + delta) % 360 + 360) % 360);
}

// ---------------------------------------------------------------- keyboard
addEventListener('keydown', (e) => {
  if ($('#shell').inert) return;
  const mod = e.ctrlKey || e.metaKey;
  if (mod && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    keys.close();
    palette.toggle();
    return;
  }
  if (e.target instanceof Element && e.target.matches('input,select,textarea')) return;
  if (palette.isOpen()) return; // palette input owns its keys
  if (keys.isOpen()) {
    if (e.key === 'Escape' || e.key === '?') { e.preventDefault(); keys.close(); }
    return;
  }
  if (mod || e.altKey) return;
  if (e.key === '?') { e.preventDefault(); keys.open(); return; }
  const k = e.key.toLowerCase();
  if (k === 'f') {
    if (!e.repeat) setShowMode(!showMode);
    return;
  }
  if (e.key === 'Escape') {
    if (showMode) setShowMode(false);
    else selectUnit(null);
    return;
  }
  if (e.key.length === 1 && e.key >= '1' && e.key <= '8') {
    if (e.repeat) return;
    const fx = state?.effects[Number(e.key) - 1];
    if (fx) pickEffect(fx.name);
    return;
  }
  if (selectedUid && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) {
    e.preventDefault();
    nudgeUnit(selectedUid, (e.key === 'ArrowLeft' || e.key === 'ArrowDown') ? -5 : 5);
  }
});

// ---------------------------------------------------------------- WS stream
let sawPreview = false;
let previewReadback = null;

async function refreshResumedPreview() {
  const controller = new AbortController();
  const priorState = state;
  previewReadback = controller;
  ui.setWsBanner(false, 'Refreshing preview state…');
  try {
    await withRequestDeadline((signal) => loadState(false, signal, { priorState }), controller);
    if (previewReadback === controller) ui.setWsBanner(false);
  } catch {
    if (previewReadback === controller) {
      ui.setWsBanner(false, 'Preview resumed; state refresh failed. Reload to verify the layout.');
    }
  } finally {
    if (previewReadback === controller) previewReadback = null;
  }
}

connectWS({
  onFrame: (colors) => { applyFrame(colors); bridge?.frame(colors); },
  onOverlay: ui.setOverlay,
  onMeta: (meta) => {
    if (meta.bridge) ui.setBridgeStatus(meta.bridge, totalLeds());
    if (meta.telemetry) ui.setTelemetry(meta.telemetry);
    if (meta.master) {
      if (state) state.master = meta.master;
      ui.updateMaster(meta.master);
    }
    if (meta.effect && state && meta.effect !== state.engine.effect) {
      state.engine.effect = meta.effect;
      if (meta.params) state.engine.params = meta.params;
      ui.renderEffects(state, pickEffect);
      ui.renderParams(state, changeParam);
    } else if (state && meta.effect && meta.params) {
      state.engine.params = meta.params;
      ui.updateParams(meta.params);
    }
  },
  onStatus: (s) => {
    if (s === 'reconnecting') {
      previewReadback?.abort();
      previewReadback = null;
      ui.setWsBanner(true);
      ui.setWsRate(null);
      ui.setOverlay(null, null);
    } else {
      if (sawPreview && state) void refreshResumedPreview();
      else ui.setWsBanner(false);
      sawPreview = true;
    }
  },
  onRate: (rate) => ui.setWsRate(rate),
});

// swatches at 8 Hz — cheap DOM writes, decoupled from the 30 Hz stream
setInterval(() => ui.updateSwatches(unitMeanColor), 125);

// ---------------------------------------------------------------- loop
function resize() { vp.resize(); bridge?.resize(); }
addEventListener('resize', resize);

function loop(now) {
  rig?.tick(now);
  vp.controls.update();
  vp.render();
  updateReadout();
  requestAnimationFrame(loop);
}

async function withRequestDeadline(load, controller = new AbortController(), timeoutMs = 5000) {
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await load(controller.signal);
  } finally {
    clearTimeout(timer);
  }
}

async function loadInitialState() {
  const status = $('#startup-status');
  const retry = $('#startup-retry');
  let retried = false;
  while (true) {
    try {
      await withRequestDeadline((signal) => loadState(true, signal));
      return retried;
    } catch {
      status.textContent = 'Could not load Aurora. Check the connection and retry.';
      retry.hidden = false;
      retry.disabled = false;
      retry.focus();
      await new Promise((resolve) => retry.addEventListener('click', resolve, { once: true }));
      retried = true;
      retry.disabled = true;
      status.textContent = 'Connecting to Aurora…';
    }
  }
}

const recovered = await loadInitialState();
await loadPresets();
resize();
rig.frameInitial();
$('#shell').inert = false;
$('#startup').hidden = true;
if (recovered) ($('#effects .active') ?? $('#effects button'))?.focus();
requestAnimationFrame(loop);

// debug params: ?show=1 enters show mode, ?palette=1 opens the palette
const q = new URLSearchParams(location.search);
if (q.has('show')) setShowMode(true);
if (q.has('palette')) palette.open();

// debug/verification handle (console + automated checks)
window.__aurora = {
  vp, getEntry, state: () => state, rig: () => rig,
  pickAt: (x, y) => rayUid({
    clientX: canvas.getBoundingClientRect().left + x,
    clientY: canvas.getBoundingClientRect().top + y,
  }),
  hoverUnit, selectUnit, setShowMode, palette, keys, toast,
  bridge: () => bridge, presets: () => presets,
};

// headless self-test: /?selftest — results go to the console as AURORA-SELFTEST
if (location.search.includes('selftest')) {
  setTimeout(() => {
    const rect = canvas.getBoundingClientRect();
    const proj = (uid, liftY = 10) => {
      const e = getEntry(uid);
      const p = e.center.clone();
      p.y += liftY;
      p.project(vp.camera);
      return [(p.x * 0.5 + 0.5) * rect.width, (-p.y * 0.5 + 0.5) * rect.height];
    };
    const [dx, dy] = proj('fan-4');
    const pickDeck = window.__aurora.pickAt(dx, dy);
    hoverUnit(pickDeck, '3d');
    const hoverRows = [...document.querySelectorAll('.tree-row.hover3d')]
      .map((r) => r.querySelector('.uid').textContent);
    hoverUnit(null, '3d');
    let cubeFace = null;
    for (let ox = 15; ox <= 90 && !cubeFace; ox += 8) {
      for (let oy = 15; oy <= 90; oy += 8) {
        const f = vp.cubePick(rect.width - ox, oy);
        if (f && f !== 'none') { cubeFace = f; break; }
      }
    }
    // palette round-trip
    palette.open();
    const palCount = document.querySelectorAll('#pal-list li[role="option"]').length;
    const palInput = document.getElementById('pal-input');
    palInput.value = 'sweep';
    palInput.dispatchEvent(new Event('input'));
    const palFirst = document.querySelector('#pal-list li[role="option"] span')?.textContent ?? null;
    palette.close();
    const ext = performance.getEntriesByType('resource')
      .map((r) => new URL(r.name).origin)
      .filter((o) => o !== location.origin);
    console.log('AURORA-SELFTEST', JSON.stringify({
      pickDeck, hoverRows, cubeFace,
      bridgeChannels: bridge?.channels ?? 0,
      palCount, palFirst,
      externalOrigins: [...new Set(ext)],
      canvas: [rect.width, rect.height],
    }));
  }, 4000);
}
