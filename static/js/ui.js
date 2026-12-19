// Shell UI: status bar, unit tree, inspector (effects / params / unit editor).
const $ = (s) => document.querySelector(s);

// ---------------------------------------------------------------- formatting
export function fmtValue(spec, value) {
  const v = Number(value);
  const step = Number(spec?.step ?? 1);
  // Quarter turns need two digits even though the step exceeds 0.1.
  const dec = String(step).split('.')[1]?.length ?? 0;
  let unit = '';
  const label = spec?.label ?? '';
  if (/\(deg\)/i.test(label)) unit = '°';
  else if (/\(mm\)/i.test(label)) unit = ' mm';
  else if (/scale/i.test(label)) unit = ' ×';
  else if (/fps/i.test(label)) unit = ' fps';
  return v.toFixed(dec) + unit;
}

export function stripUnit(label) {
  return label.replace(/\s*\((deg|mm)\)\s*$/i, '');
}

function fmtUptime(s) {
  s = Math.floor(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return `${h}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
}

// ---------------------------------------------------------------- status bar
const REASONS = {
  preview_only: 'preview only · hardware disabled',
  sdk_not_listening: 'iCUE SDK unavailable — remote session?',
  icue_not_running: 'iCUE not running',
  no_device: 'no LINK device found',
};

export function setBridgeStatus(bridge, ledCountFallback) {
  const dot = $('#hw-dot');
  const label = $('#hw-label');
  const detail = $('#hw-detail');
  const state = bridge?.state ?? 'disconnected';
  const leds = bridge?.led_count || ledCountFallback || 0;
  dot.className = 'dot';
  if (state === 'connected') {
    dot.classList.add('ok');
    label.textContent = 'HARDWARE';
    detail.textContent = `${bridge.device ?? 'device'} · ${leds} LED`;
  } else if (state === 'connecting') {
    dot.classList.add('warn');
    label.textContent = 'CONNECTING';
    detail.textContent = '';
  } else {
    label.textContent = 'SIMULATOR';
    const reason = bridge?.reason ? REASONS[bridge.reason] ?? bridge.reason
      : bridge?.sdk_available === false ? 'cuesdk not installed'
        : 'SDK bridge idle';
    detail.textContent = `${reason} · ${leds} LED twin`;
  }
}

export function setTelemetry(t) {
  $('#t-fps').textContent = t?.fps != null ? Number(t.fps).toFixed(1) : '—';
  $('#t-frame').textContent = t?.frame_ms != null
    ? `${Number(t.frame_ms).toFixed(1)}ms` : '—';
  $('#t-drop').textContent = t?.frames_dropped != null ? String(t.frames_dropped) : '—';
  $('#t-up').textContent = t?.uptime_s != null ? fmtUptime(t.uptime_s) : '—';
}

export function setWsRate(rate) {
  $('#t-ws').textContent = rate == null ? '—' : `${rate}/s`;
}

export function setWsBanner(reconnecting, message = '') {
  // Keep one live region mounted in both modes. Empty text leaves no badge.
  $('#ws-banner').textContent = reconnecting ? 'Preview waiting for frames…' : message;
}

// ---------------------------------------------------------------- master
function escHTML(s) {
  return String(s).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

const MASTER_SPEC = {
  brightness: { min: 0, max: 1, step: 0.01, label: 'Brightness', fmt: (v) => `${Math.round(v * 100)} %` },
  gamma: { min: 0.5, max: 3, step: 0.05, label: 'Gamma', fmt: (v) => `γ ${Number(v).toFixed(2)}` },
};
let masterEls = null;

export function renderMaster(master, onChange, isEditing) {
  const box = $('#master');
  box.innerHTML = '';
  masterEls = {};
  for (const [name, spec] of Object.entries(MASTER_SPEC)) {
    const div = document.createElement('div');
    div.className = 'param';
    const lab = document.createElement('label');
    const sp = document.createElement('span');
    sp.textContent = spec.label;
    const out = document.createElement('output');
    lab.append(sp, out);
    const input = document.createElement('input');
    Object.assign(input, {
      type: 'range', min: spec.min, max: spec.max, step: spec.step,
      value: master?.[name] ?? 1,
    });
    input.setAttribute('aria-label', `Master ${spec.label.toLowerCase()}`);
    input.setAttribute('aria-describedby', 'master-status');
    const sync = () => {
      out.textContent = spec.fmt(input.value);
      input.setAttribute('aria-valuetext', spec.fmt(input.value));
    };
    sync();
    input.addEventListener('input', () => { sync(); onChange(name, parseFloat(input.value)); });
    div.append(lab, input);
    box.appendChild(div);
    // Range controls can stay focused indefinitely after a drag.
    let dragging = false;
    function endDrag() {
      dragging = false;
      window.removeEventListener('pointerup', endDrag, true);
      window.removeEventListener('pointercancel', endDrag, true);
      window.removeEventListener('blur', endDrag);
    }
    input.onpointerdown = () => {
      dragging = true;
      // Mouse release can land outside the range without blurring it.
      window.addEventListener('pointerup', endDrag, true);
      window.addEventListener('pointercancel', endDrag, true);
      window.addEventListener('blur', endDrag);
    };
    input.onblur = endDrag;
    masterEls[name] = { input, out, spec, busy: () => dragging || isEditing?.(name) };
  }
}

export function updateMaster(master) {
  if (!masterEls || !master) return;
  for (const [name, el] of Object.entries(masterEls)) {
    if (master[name] == null || el.busy()) continue;
    el.input.value = master[name];
    el.out.textContent = el.spec.fmt(master[name]);
    el.input.setAttribute('aria-valuetext', el.spec.fmt(master[name]));
  }
}

// ---------------------------------------------------------------- presets
export function renderPresets(presets, { onApply, onDelete }) {
  const box = $('#preset-rows');
  box.innerHTML = '';
  if (!presets.length) {
    box.innerHTML = '<p class="dim empty">no presets — the current look can be saved</p>';
    return;
  }
  for (const p of presets) {
    const row = document.createElement('div');
    row.className = 'preset-row';
    const apply = document.createElement('button');
    apply.type = 'button';
    apply.className = 'preset-apply';
    apply.setAttribute('aria-label', `Apply preset ${p.name}`);
    apply.innerHTML = `<span class="p-name">${escHTML(p.name)}</span><span class="fx">${escHTML(p.effect ?? '')}</span>`;
    apply.onclick = () => onApply(p.name);
    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'preset-del';
    let armed = false;
    let pending = false;
    function setArmed(value) {
      armed = value;
      del.classList.toggle('arm', value);
      del.textContent = value ? 'Confirm' : '×';
      del.setAttribute('aria-label', value
        ? `Confirm deletion of preset ${p.name}`
        : `Delete preset ${p.name} (asks to confirm)`);
    }
    setArmed(false);
    del.addEventListener('blur', () => setArmed(false));
    del.addEventListener('keydown', (e) => {
      // Enter activates a native button on keydown, including auto-repeat.
      if (e.key === 'Enter' && e.repeat) e.preventDefault();
      if (e.key === 'Escape' && armed) {
        e.preventDefault();
        e.stopPropagation();
        setArmed(false);
      }
    });
    del.onclick = async () => {
      if (pending) return;
      if (!armed) {
        setArmed(true);
        del.focus({ preventScroll: true });
        return;
      }
      setArmed(false);
      pending = true;
      del.setAttribute('aria-disabled', 'true');
      try {
        await onDelete(p.name);
      } finally {
        pending = false;
        del.removeAttribute('aria-disabled');
      }
    };
    row.append(apply, del);
    box.appendChild(row);
  }
}

// ---------------------------------------------------------------- unit tree
const GROUPS = [
  { key: 'top', label: 'ROOF (RADIATOR)' },
  { key: 'deck', label: 'DECK' },
  { key: 'wall', label: 'RIGHT END' },
  { key: 'pump', label: 'PUMP' },
];

const rowByUid = new Map();

export function buildTree(layout, { onHover, onSelect, selectedUid = null }) {
  const box = $('#tree-groups');
  const active = document.activeElement;
  const focusedUid = active && box.contains(active) ? active.dataset.uid : null;
  box.innerHTML = '';
  rowByUid.clear();
  for (const g of GROUPS) {
    const units = layout.units.filter((u) => u.slot.split('-')[0] === g.key);
    if (!units.length) continue;
    const div = document.createElement('div');
    div.className = 'tree-group';
    const h = document.createElement('div');
    h.className = 'tree-group-h';
    h.textContent = g.label;
    div.appendChild(h);
    for (const u of units.slice().sort((a, b) => a.slot.localeCompare(b.slot))) {
      const row = document.createElement('button');
      row.className = 'tree-row';
      row.type = 'button';
      row.dataset.uid = u.uid;
      row.setAttribute('aria-label', `${u.uid} in ${u.slot}, ${u.led_ids.length} LEDs`);
      row.innerHTML = `
        <span class="swatch" aria-hidden="true"></span>
        <span class="uid">${u.uid}</span>
        <span class="meta">${u.slot} · ${u.led_ids.length}</span>`;
      row.addEventListener('mouseenter', () => onHover(u.uid));
      row.addEventListener('mouseleave', () => onHover(null));
      row.addEventListener('focus', () => onHover(u.uid));
      row.addEventListener('blur', () => onHover(null));
      row.addEventListener('click', () => onSelect(u.uid));
      div.appendChild(row);
      rowByUid.set(u.uid, row);
    }
    box.appendChild(div);
  }
  setTreeSelected(selectedUid);
  // A readback can move this fan to another group without changing its identity.
  if (focusedUid) rowByUid.get(focusedUid)?.focus({ preventScroll: true });
}

export function updateSwatches(meanColorFn) {
  for (const [uid, row] of rowByUid) {
    const c = meanColorFn(uid);
    if (c) row.querySelector('.swatch').style.background = `rgb(${c[0]},${c[1]},${c[2]})`;
  }
}

export function setTreeHover(uid) {
  for (const [id, row] of rowByUid) row.classList.toggle('hover3d', id === uid);
}

export function setTreeSelected(uid) {
  for (const [id, row] of rowByUid) {
    row.classList.toggle('active', id === uid);
    row.setAttribute('aria-pressed', String(id === uid));
  }
}

// ---------------------------------------------------------------- effects
export function renderEffects(state, onPick) {
  const box = $('#effects');
  const buttons = box.children;
  // A local or streamed selection changes the pressed state, not the list.
  // Reuse the buttons so a keyboard user keeps their place in the grid.
  const sameCatalog = state.effects.length === buttons.length &&
    state.effects.every((fx, i) => buttons[i].dataset.name === fx.name && buttons[i].title === fx.label);
  if (!sameCatalog) {
    box.innerHTML = '';
    for (const fx of state.effects) {
      const b = document.createElement('button');
      b.type = 'button';
      const m = fx.label.match(/^(.*?)\s*\((.*)\)\s*$/);
      if (m) b.innerHTML = `<span>${m[1]}</span><span class="fx-sub">${m[2]}</span>`;
      else b.innerHTML = `<span>${fx.label}</span>`;
      b.dataset.name = fx.name;
      b.title = fx.label;
      box.appendChild(b);
    }
  }
  for (const b of buttons) {
    const active = state.engine.effect === b.dataset.name;
    b.classList.toggle('active', active);
    b.setAttribute('aria-pressed', String(active));
    b.onclick = () => onPick(b.dataset.name);
  }
}

const paramUpdates = new Map();

export function updateParams(params) {
  for (const [name, update] of paramUpdates) {
    if (params[name] != null) update(params[name]);
  }
}

export function renderParams(state, onChange) {
  paramUpdates.clear();
  const fx = state.effects.find((f) => f.name === state.engine.effect);
  const box = $('#params');
  box.innerHTML = '';
  const entries = fx ? Object.entries(fx.params) : [];
  if (!entries.length) {
    box.innerHTML = '<p class="dim empty">no adjustable parameters</p>';
    return;
  }
  for (const [name, spec] of entries) {
    const div = document.createElement('div');
    div.className = 'param';
    const current = state.engine.params[name] ?? spec.default;
    const lab = document.createElement('label');
    lab.innerHTML = `<span>${stripUnit(spec.label)}</span><output>${fmtValue(spec, current)}</output>`;
    div.appendChild(lab);
    const input = document.createElement('input');
    Object.assign(input, {
      type: 'range', min: spec.min, max: spec.max, step: spec.step, value: current,
    });
    input.setAttribute('aria-label', stripUnit(spec.label));
    const sync = () => {
      lab.querySelector('output').textContent = fmtValue(spec, input.value);
      input.setAttribute('aria-valuetext', fmtValue(spec, input.value));
    };
    sync();
    // A second controller can change the same effect. Keep the slider DOM
    // (and focus), but don't let a stream echo interrupt a local edit.
    let editing = false;
    let pending = 0;
    input.oninput = () => { editing = true; sync(); };
    input.onblur = input.onpointerup = input.onpointercancel = () => { editing = false; };
    input.onchange = async () => {
      editing = false;
      pending++;
      try { await onChange(name, parseFloat(input.value), fx.name); }
      finally { pending--; }
    };
    paramUpdates.set(name, (value) => {
      if (editing || pending || Number(input.value) === value) return;
      input.value = value;
      sync();
    });
    div.appendChild(input);
    box.appendChild(div);
  }
}

// ---------------------------------------------------------------- unit editor
// The stream can report an overlay before the editor opens or while a
// calibration edit rebuilds it. Keep the active identify target, not a timer.
let identifyingUid = null;

export function renderUnitEditor(state, uid, { onPatch, onIdentify, onRotate, onNudge }) {
  const box = $('#unit');
  const unit = state.layout.units.find((u) => u.uid === uid);
  if (!unit) {
    box.innerHTML = '<p class="dim empty">click a unit in the viewport or the tree</p>';
    return;
  }
  // Layout readbacks rebuild these controls. Keep keyboard focus only
  // when it is still inside the inspector for this same unit.
  const active = document.activeElement;
  const focusId = active && box.contains(active) && box.querySelector('#identify-btn')?.dataset.uid === uid
    ? active.id : null;
  const rotationDraft = focusId === 'u-rot' && active.dataset.drafting === 'true'
    ? active.value : null;
  // Removing the focused input can dispatch a native change. Recovery
  // transfers the draft instead of implicitly committing it on that blur.
  if (rotationDraft !== null) {
    active.onchange = null;
    active.onblur = null;
  }
  const moves = new Map();
  const slotOptions = Object.keys(state.layout.slots).map((slot) => {
    if (slot === unit.slot) return `<option selected>${slot}</option>`;
    if (unit.kind === 'pump') {
      if (slot !== 'pump') return '';
      // Older layouts may have put the pump on a fan mount.
      moves.set(slot, { slot });
      return '<option>pump</option>';
    }
    if (slot === 'pump') return '';
    const others = state.layout.units.filter((u) => u.slot === slot);
    // No unique swap target on legacy layouts with overlapping fans.
    if (others.length > 1 || others[0]?.kind === 'pump' || (others.length && unit.slot === 'pump')) {
      return `<option disabled>${slot} (busy)</option>`;
    }
    const swapWith = others[0]?.uid ?? null;
    moves.set(slot, { slot, swapWith });
    return `<option value="${slot}">${slot}${swapWith ? ' ⇄ ' + escHTML(swapWith) : ''}</option>`;
  }).join('');
  const [px, py, pz] = state.layout.slots[unit.slot][0];
  box.innerHTML = `
    <div class="row"><span class="uid">${unit.uid}</span><span class="val">${unit.led_ids.length} LED</span></div>
    <div class="row"><span>position</span><span class="val">${px.toFixed(0)} ${py.toFixed(0)} ${pz.toFixed(0)} mm</span></div>
    <div class="row"><span>slot</span><select id="u-slot" aria-label="Mount slot">${slotOptions}</select></div>
    <div class="row"><span>rotation</span>
      <div class="rotation-tools" role="group" aria-label="Ring rotation controls">
        <button type="button" id="u-rot-minus" class="btn" aria-label="Decrease ring rotation by 5 degrees">−5°</button>
        <input id="u-rot" type="number" step="5" value="${unit.rotation_deg}" aria-label="Ring rotation, degrees">
        <button type="button" id="u-rot-plus" class="btn" aria-label="Increase ring rotation by 5 degrees">+5°</button>
      </div>
    </div>
    <div class="row"><span>flipped</span><input id="u-flip" type="checkbox" ${unit.flipped ? 'checked' : ''} aria-label="Ring direction flipped"></div>
    <button id="identify-btn" class="btn">IDENTIFY <span class="dim">LED 0 red · 1 green</span></button>`;
  const readOnly = state.layout_editable === false;
  $('#u-slot').disabled = readOnly || !moves.size;
  $('#u-slot').onchange = (e) => {
    const patch = moves.get(e.target.value);
    if (patch) onPatch(patch);
  };
  const rotation = $('#u-rot');
  rotation.disabled = readOnly;
  if (rotationDraft !== null && !readOnly) {
    rotation.value = rotationDraft;
    rotation.dataset.drafting = 'true';
  }
  rotation.oninput = () => { rotation.dataset.drafting = 'true'; };
  function commitRotation() {
    delete rotation.dataset.drafting;
    const angle = rotation.valueAsNumber;
    if (Number.isFinite(angle)) onRotate(uid, angle);
  }
  rotation.onchange = commitRotation;
  if (rotationDraft !== null) {
    // Native change does not fire for a programmatically restored value.
    rotation.onblur = () => {
      if (rotation.dataset.drafting === 'true') commitRotation();
    };
  }
  for (const [id, delta] of [['#u-rot-minus', -5], ['#u-rot-plus', 5]]) {
    const nudge = $(id);
    nudge.disabled = readOnly;
    nudge.onclick = () => {
      if (document.activeElement === rotation) rotation.blur();
      onNudge(uid, delta);
    };
    nudge.onkeydown = (e) => {
      if (e.key === 'Enter' && e.repeat) e.preventDefault();
    };
  }
  const flip = $('#u-flip');
  flip.disabled = readOnly;
  flip.onchange = (e) => onPatch({ flipped: e.target.checked });
  const btn = $('#identify-btn');
  btn.dataset.uid = unit.uid;
  btn.onclick = () => onIdentify(unit.uid);
  syncIdentify(btn);
  if (focusId) document.getElementById(focusId)?.focus({ preventScroll: true });
}

function syncIdentify(btn) {
  if (!btn) return;
  const active = identifyingUid === btn.dataset.uid;
  btn.classList.toggle('identifying', active);
}

export function setOverlay(uid, mode) {
  identifyingUid = mode === 'sweep' ? null : uid;
  syncIdentify($('#identify-btn'));
  const tag = $('#overlay-tag');
  tag.textContent = uid ? `${mode === 'sweep' ? 'SWEEP' : 'IDENTIFY'} · ${uid}` : '';
  tag.style.display = uid ? 'block' : 'none';
}

// ---------------------------------------------------------------- readout
export function readoutHTML(unit, pos) {
  return `
    <div class="r-uid">${unit.uid}</div>
    <div><span class="r-k">slot </span>${unit.slot} · ${unit.led_ids.length} LED</div>
    <div><span class="r-k">rot </span>${Number(unit.rotation_deg).toFixed(0)}° · <span class="r-k">flip </span>${unit.flipped ? 'Y' : 'N'}</div>
    <div><span class="r-k">pos </span>${pos.map((v) => v.toFixed(0)).join(' ')} mm</div>`;
}
