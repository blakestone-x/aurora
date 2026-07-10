import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

// ---------------------------------------------------------------- state
let state = null;            // /api/state payload
let ledMeshes = [];          // flat, engine order
let haloSprites = [];
let unitGroups = new Map();  // uid -> THREE.Group
let selectedUid = null;

const $ = (s) => document.querySelector(s);

// ---------------------------------------------------------------- scene
const canvas = $('#scene');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0b0e13);
scene.fog = new THREE.Fog(0x0b0e13, 900, 2200);

const camera = new THREE.PerspectiveCamera(45, 1, 1, 5000);
camera.position.set(760, 420, 700);

const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;

scene.add(new THREE.AmbientLight(0x8899aa, 0.5));
const key = new THREE.DirectionalLight(0xffffff, 0.6);
key.position.set(400, 800, 600);
scene.add(key);

// blueprint floor
const grid = new THREE.GridHelper(2000, 40, 0x232a35, 0x161b23);
grid.position.y = -6;
scene.add(grid);

const haloTexture = makeHaloTexture();

function makeHaloTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d');
  const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grad.addColorStop(0, 'rgba(255,255,255,1)');
  grad.addColorStop(0.35, 'rgba(255,255,255,0.35)');
  grad.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = grad;
  g.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(c);
}

function buildCase(caseDims) {
  const { w, h, d } = caseDims;
  const box = new THREE.BoxGeometry(w, h, d);
  const edges = new THREE.EdgesGeometry(box);
  const frame = new THREE.LineSegments(
    edges, new THREE.LineBasicMaterial({ color: 0x2e3745 }));
  frame.position.set(w / 2, h / 2, d / 2);
  scene.add(frame);
  controls.target.set(w / 2, h / 2 - 40, d / 2);
}

function buildUnits(layout) {
  unitGroups.forEach((g) => scene.remove(g));
  unitGroups.clear();
  ledMeshes = [];
  haloSprites = [];

  for (const unit of layout.units) {
    const [pos, normal] = slotGeometry(layout, unit.slot);
    // Group is unrotated: LED offsets are computed in world space with the
    // SAME basis as aurora/layout.py so the twin never lies about angles.
    const group = new THREE.Group();
    group.position.set(...pos);

    const isPump = unit.kind === 'pump';
    const bodyR = isPump ? 34 : 58;
    const body = new THREE.Mesh(
      new THREE.CylinderGeometry(bodyR, bodyR, isPump ? 26 : 25, 36),
      new THREE.MeshStandardMaterial({
        color: 0x151a22, roughness: 0.55, metalness: 0.35,
      }));
    orient(body, normal);
    body.userData.uid = unit.uid;
    group.add(body);

    const nv = new THREE.Vector3(...normal).normalize();
    const ref = Math.abs(nv.y) < 0.9
      ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(0, 0, 1);
    const u = new THREE.Vector3().crossVectors(nv, ref).normalize();
    const v = new THREE.Vector3().crossVectors(nv, u);
    const lift = nv.clone().multiplyScalar(isPump ? 15 : 14);

    const ringR = isPump ? 26 : 17;
    const n = unit.led_ids.length;
    const dir = unit.flipped ? -1 : 1;
    for (let j = 0; j < n; j++) {
      const a = (unit.rotation_deg * Math.PI / 180) + dir * 2 * Math.PI * j / n;
      const off = u.clone().multiplyScalar(ringR * Math.cos(a))
        .add(v.clone().multiplyScalar(ringR * Math.sin(a))).add(lift);
      const led = new THREE.Mesh(
        new THREE.SphereGeometry(4.5, 10, 10),
        new THREE.MeshBasicMaterial({ color: 0x000000 }));
      led.position.copy(off);
      led.userData.uid = unit.uid;
      group.add(led);
      ledMeshes.push(led);

      const halo = new THREE.Sprite(new THREE.SpriteMaterial({
        map: haloTexture, color: 0x000000,
        blending: THREE.AdditiveBlending, depthWrite: false,
        transparent: true, opacity: 0.9,
      }));
      halo.scale.set(30, 30, 1);
      halo.position.copy(off);
      group.add(halo);
      haloSprites.push(halo);
    }
    scene.add(group);
    unitGroups.set(unit.uid, group);
  }
}

function slotGeometry(layout, slot) {
  const [pos, normal] = layout.slots[slot];
  return [pos, normal];
}

function orient(mesh, normal) {
  // cylinder geometry axis is +Y; align it with the unit's normal
  const n = new THREE.Vector3(...normal);
  const q = new THREE.Quaternion().setFromUnitVectors(
    new THREE.Vector3(0, 1, 0), n.normalize());
  mesh.setRotationFromQuaternion(q);
}

// engine order = layout.units order, leds in ring order → matches meshes
function applyFrame(colors) {
  const count = Math.min(ledMeshes.length, colors.length / 3);
  for (let i = 0; i < count; i++) {
    const r = colors[i * 3] / 255, g = colors[i * 3 + 1] / 255, b = colors[i * 3 + 2] / 255;
    ledMeshes[i].material.color.setRGB(r, g, b);
    haloSprites[i].material.color.setRGB(r * 0.9, g * 0.9, b * 0.9);
    const lum = Math.max(r, g, b);
    haloSprites[i].material.opacity = lum * 0.85;
    const s = 18 + lum * 26;
    haloSprites[i].scale.set(s, s, 1);
  }
}

// ---------------------------------------------------------------- picking
const raycaster = new THREE.Raycaster();
canvas.addEventListener('pointerdown', (e) => {
  if (e.button !== 0) return;
  const rect = canvas.getBoundingClientRect();
  const ndc = new THREE.Vector2(
    ((e.clientX - rect.left) / rect.width) * 2 - 1,
    -((e.clientY - rect.top) / rect.height) * 2 + 1);
  raycaster.setFromCamera(ndc, camera);
  const hits = raycaster.intersectObjects(scene.children, true);
  const hit = hits.find((h) => h.object.userData.uid);
  if (hit) selectUnit(hit.object.userData.uid);
});

async function selectUnit(uid) {
  selectedUid = uid;
  renderUnitPanel();
  await fetch(`/api/identify/${uid}`, { method: 'POST' });
  const btn = $('#identify-btn');
  if (btn) {
    btn.classList.add('identifying');
    setTimeout(() => btn.classList.remove('identifying'), 6000);
  }
}

// ---------------------------------------------------------------- rail UI
function renderEffects() {
  const box = $('#effects');
  box.innerHTML = '';
  for (const fx of state.effects) {
    const b = document.createElement('button');
    b.textContent = fx.label;
    b.dataset.name = fx.name;
    if (state.engine.effect === fx.name) b.classList.add('active');
    b.onclick = async () => {
      await fetch(`/api/effect/${fx.name}`, { method: 'POST' });
      await loadState(false);   // pick up the server's real params
      renderEffects();
      renderParams();
    };
    box.appendChild(b);
  }
}

function renderParams() {
  const fx = state.effects.find((f) => f.name === state.engine.effect);
  const box = $('#params');
  box.innerHTML = '';
  const entries = fx ? Object.entries(fx.params) : [];
  if (!entries.length) {
    box.innerHTML = '<p class="dim">no adjustable parameters</p>';
    return;
  }
  for (const [name, spec] of entries) {
    const div = document.createElement('div');
    div.className = 'param';
    const current = state.engine.params[name] ?? spec.default;
    div.innerHTML = `<label>${spec.label}<output>${current}</output></label>`;
    const input = document.createElement('input');
    Object.assign(input, { type: 'range', min: spec.min, max: spec.max, step: spec.step, value: current });
    input.oninput = () => { div.querySelector('output').textContent = input.value; };
    input.onchange = async () => {
      state.engine.params[name] = parseFloat(input.value);
      await fetch('/api/params', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ [name]: parseFloat(input.value) }),
      });
    };
    div.appendChild(input);
    box.appendChild(div);
  }
}

function renderUnitPanel() {
  const box = $('#unit');
  const unit = state.layout.units.find((u) => u.uid === selectedUid);
  if (!unit) { box.innerHTML = '<p class="dim">click a fan in the viewport</p>'; return; }
  const slotOptions = Object.keys(state.layout.slots)
    .map((s) => `<option ${s === unit.slot ? 'selected' : ''}>${s}</option>`).join('');
  box.innerHTML = `
    <div class="row"><span class="uid">${unit.uid}</span><span class="mono">${unit.led_ids.length} LEDs</span></div>
    <div class="row"><span>slot</span><select id="u-slot">${slotOptions}</select></div>
    <div class="row"><span>rotation</span><input id="u-rot" type="number" step="5" value="${unit.rotation_deg}"></div>
    <div class="row"><span>flipped</span><input id="u-flip" type="checkbox" ${unit.flipped ? 'checked' : ''}></div>
    <button id="identify-btn">identify on hardware</button>`;
  const patch = async (p) => {
    await fetch('/api/layout/unit', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ uid: unit.uid, ...p }),
    });
    await loadState(false);
    buildUnits(state.layout);
    renderUnitPanel();
  };
  $('#u-slot').onchange = (e) => patch({ slot: e.target.value });
  $('#u-rot').onchange = (e) => {
    const v = parseFloat(e.target.value);
    if (Number.isFinite(v)) patch({ rotation_deg: v });
  };
  $('#u-flip').onchange = (e) => patch({ flipped: e.target.checked });
  $('#identify-btn').onclick = () => selectUnit(unit.uid);
}

// image upload
const fileInput = $('#file');
const drop = $('#drop');
fileInput.onchange = () => fileInput.files[0] && sendImage(fileInput.files[0]);
drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
drop.ondragleave = () => drop.classList.remove('over');
drop.ondrop = (e) => {
  e.preventDefault();
  drop.classList.remove('over');
  if (e.dataTransfer.files[0]) sendImage(e.dataTransfer.files[0]);
};

async function sendImage(file) {
  const fd = new FormData();
  fd.append('file', file);
  await fetch('/api/image', { method: 'POST', body: fd });
  state.engine.effect = 'image';
  renderEffects();
  renderParams();
}

$('#sweep-btn').onclick = () => fetch('/api/sweep', {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ per_unit: 3 }),
});

// show mode: F hides all chrome
addEventListener('keydown', (e) => {
  if (e.key.toLowerCase() === 'f' && !e.target.matches('input,select')) {
    document.body.classList.toggle('show-mode');
    $('#rail').style.display = document.body.classList.contains('show-mode') ? 'none' : '';
    $('#topbar').style.display = document.body.classList.contains('show-mode') ? 'none' : '';
    resize();
  }
});

// ---------------------------------------------------------------- wiring
async function loadState(build = true) {
  const r = await fetch('/api/state');
  state = await r.json();
  if (build) {
    buildCase(state.layout.case);
    buildUnits(state.layout);
    renderEffects();
    renderParams();
  }
  const hw = state.bridge;
  $('#hw').textContent = hw.device
    ? `${hw.device} · ${hw.led_count} LEDs`
    : 'no hardware (simulator)';
}

function connectWS() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onopen = () => { $('#conn').textContent = 'live'; $('#conn').className = 'mono ok'; };
  ws.onmessage = (e) => {
    const msg = JSON.parse(e.data);
    if (msg.type === 'frame') {
      applyFrame(msg.colors);
      const tag = $('#overlay-tag');
      if (msg.overlay) {
        tag.textContent = `${msg.mode === 'sweep' ? 'SWEEP' : 'IDENTIFY'}: ${msg.overlay}`;
        tag.style.display = 'block';
      } else {
        tag.style.display = 'none';
      }
    }
  };
  ws.onclose = () => {
    $('#conn').textContent = 'reconnecting…';
    $('#conn').className = 'mono sim';
    setTimeout(connectWS, 1500);
  };
}

function resize() {
  const rect = canvas.parentElement.getBoundingClientRect();
  renderer.setSize(rect.width, rect.height, false);
  camera.aspect = rect.width / rect.height;
  camera.updateProjectionMatrix();
}
addEventListener('resize', resize);

function loop() {
  controls.update();
  renderer.render(scene, camera);
  requestAnimationFrame(loop);
}

await loadState();
resize();
connectWS();
loop();
