// Units: fan/pump geometry, LED ring placement, frame application,
// hover/select tinting.
//
// LED world-position math MUST stay identical to aurora/layout.py:
//   ref = |n.y| < 0.9 ? +Y : +Z
//   u = normalize(cross(n, ref)); v = cross(n, u)
//   angle_j = rotation_deg + dir * 2*pi*j/n, dir = flipped ? -1 : +1
//   led_j = pos + ringR*cos(a)*u + ringR*sin(a)*v   (+ visual lift along n)
import * as THREE from 'three';
import { BLOOM_LAYER } from './scene.js';

const ACCENT = new THREE.Color('#55e6c8');

const FAN_RING_R = 17;
const PUMP_RING_R = 26;
const FAN_LIFT = 14;   // visual only: LEDs render on the hub face
const PUMP_LIFT = 15;

// ---------------------------------------------------------------- shared geo
let G = null;
function geos() {
  if (G) return G;
  const frameShape = new THREE.Shape();
  roundedRect(frameShape, -60, -60, 120, 120, 11);
  const hole = new THREE.Path();
  hole.absarc(0, 0, 54, 0, Math.PI * 2, true);
  frameShape.holes.push(hole);
  const frame = new THREE.ExtrudeGeometry(frameShape, {
    depth: 22, bevelEnabled: true, bevelThickness: 1.4, bevelSize: 1.4,
    bevelSegments: 2, curveSegments: 24,
  });
  frame.rotateX(-Math.PI / 2);
  frame.translate(0, -12.4, 0);

  G = {
    frame,
    hub: new THREE.CylinderGeometry(24, 25.5, 24, 32),
    hubCap: new THREE.CylinderGeometry(12.2, 13.2, 3, 24),
    groove: new THREE.TorusGeometry(17, 2.6, 8, 44).rotateX(Math.PI / 2),
    blade: new THREE.PlaneGeometry(31, 13).rotateX(-Math.PI / 2),
    screw: new THREE.CylinderGeometry(3.4, 3.4, 25.5, 10),
    strut: new THREE.BoxGeometry(29, 3, 4.6),
    led: new THREE.SphereGeometry(3.3, 10, 10),
    pumpBody: new THREE.CylinderGeometry(36, 36, 30, 48),
    pumpBezel: new THREE.CylinderGeometry(39, 37, 6, 48),
    pumpGroove: new THREE.TorusGeometry(26, 3, 8, 56).rotateX(Math.PI / 2),
    pumpCap: new THREE.CylinderGeometry(21, 22.5, 4, 48),
    pumpTop: new THREE.CylinderGeometry(14.5, 14.5, 2.2, 6),
  };
  return G;
}

function roundedRect(shape, x, y, w, h, r) {
  shape.moveTo(x + r, y);
  shape.lineTo(x + w - r, y);
  shape.absarc(x + w - r, y + r, r, -Math.PI / 2, 0, false);
  shape.lineTo(x + w, y + h - r);
  shape.absarc(x + w - r, y + h - r, r, 0, Math.PI / 2, false);
  shape.lineTo(x + r, y + h);
  shape.absarc(x + r, y + h - r, r, Math.PI / 2, Math.PI, false);
  shape.lineTo(x, y + r);
  shape.absarc(x + r, y + r, r, Math.PI, Math.PI * 1.5, false);
}

const M = {
  frame: () => new THREE.MeshStandardMaterial({ color: 0x212a38, roughness: 0.5, metalness: 0.35 }),
  hub: () => new THREE.MeshStandardMaterial({ color: 0x1a212d, roughness: 0.45, metalness: 0.4 }),
  blade: new THREE.MeshStandardMaterial({
    color: 0x141a24, roughness: 0.55, metalness: 0.2, side: THREE.DoubleSide,
  }),
  groove: new THREE.MeshStandardMaterial({ color: 0x05070a, roughness: 0.85, metalness: 0.1 }),
  screw: new THREE.MeshStandardMaterial({ color: 0x0a0d12, roughness: 0.45, metalness: 0.6 }),
  pumpBody: () => new THREE.MeshStandardMaterial({ color: 0x1a2029, roughness: 0.35, metalness: 0.55 }),
  pumpCap: () => new THREE.MeshStandardMaterial({ color: 0x10141b, roughness: 0.3, metalness: 0.5 }),
};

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
let haloTex = null;

// ---------------------------------------------------------------- module state
const entries = new Map();   // uid -> entry
let ledMats = [];            // flat, engine order
let haloMats = [];
let haloSprites = [];
let pickMeshes = [];
let hoveredUid = null;
let selectedUid = null;

export function getEntry(uid) { return entries.get(uid); }
export function getPickMeshes() { return pickMeshes; }

const SHARED_MATS = new Set([M.blade, M.groove, M.screw]);

export function buildUnits(scene, layout) {
  for (const e of entries.values()) {
    // dispose per-instance materials (frame/hub/pump factories, LED +
    // halo mats); shared singletons, cached geometries, and the shared
    // halo texture stay alive across rebuilds
    e.group.traverse((obj) => {
      if (obj.material && !SHARED_MATS.has(obj.material)) obj.material.dispose();
    });
    scene.remove(e.group);
  }
  entries.clear();
  ledMats = []; haloMats = []; haloSprites = []; pickMeshes = [];
  if (!haloTex) haloTex = makeHaloTexture();
  const g = geos();

  let ledIndex = 0;
  for (const unit of layout.units) {
    const [pos, normal] = layout.slots[unit.slot];
    const group = new THREE.Group();
    group.position.set(...pos);

    const isPump = unit.kind === 'pump';

    // orthonormal basis — same construction as aurora/layout.py
    const nv = new THREE.Vector3(...normal).normalize();
    const ref = Math.abs(nv.y) < 0.9
      ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(0, 0, 1);
    const u = new THREE.Vector3().crossVectors(nv, ref).normalize();
    const v = new THREE.Vector3().crossVectors(nv, u);

    // body orientation: local +Y -> unit normal, frame plane spanned by (v, u)
    // det(v, n, u) = +1 (right-handed)
    const q = new THREE.Quaternion().setFromRotationMatrix(
      new THREE.Matrix4().makeBasis(v.clone(), nv.clone(), u.clone()));

    const tintMats = [];
    const add = (geo, mat, y = 0, extra) => {
      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.copy(nv).multiplyScalar(y);
      mesh.quaternion.copy(q);
      mesh.userData.uid = unit.uid;
      if (extra) extra(mesh);
      group.add(mesh);
      return mesh;
    };

    if (isPump) {
      const bodyMat = M.pumpBody(); tintMats.push(bodyMat);
      const capMat = M.pumpCap(); tintMats.push(capMat);
      pickMeshes.push(add(g.pumpBody, bodyMat, 0));
      pickMeshes.push(add(g.pumpBezel, bodyMat, 13));
      add(g.pumpGroove, M.groove, 15.2);
      pickMeshes.push(add(g.pumpCap, capMat, 16.5));
      add(g.pumpTop, capMat, 18.6);
    } else {
      const frameMat = M.frame(); tintMats.push(frameMat);
      const hubMat = M.hub(); tintMats.push(hubMat);
      pickMeshes.push(add(g.frame, frameMat, 0));
      pickMeshes.push(add(g.hub, hubMat, 0));
      add(g.hubCap, hubMat, 13);
      add(g.groove, M.groove, 12.9);
      // 7 suggested blades + 4 rear struts + 4 corner screws (local space)
      const localParts = new THREE.Group();
      localParts.quaternion.copy(q);
      for (let i = 0; i < 7; i++) {
        const holder = new THREE.Group();
        holder.rotation.y = (i / 7) * Math.PI * 2;
        const blade = new THREE.Mesh(g.blade, M.blade);
        blade.position.x = 39;
        blade.rotation.x = 0.62;
        blade.userData.uid = unit.uid;
        holder.add(blade);
        localParts.add(holder);
      }
      for (let i = 0; i < 4; i++) {
        const holder = new THREE.Group();
        holder.rotation.y = (i / 4) * Math.PI * 2 + Math.PI / 4;
        const strut = new THREE.Mesh(g.strut, M.blade);
        strut.position.set(38, -9, 0);
        holder.add(strut);
        localParts.add(holder);
      }
      for (const [sx, sz] of [[52, 52], [52, -52], [-52, 52], [-52, -52]]) {
        const screw = new THREE.Mesh(g.screw, M.screw);
        screw.position.set(sx, 0, sz);
        localParts.add(screw);
      }
      group.add(localParts);
    }

    // ---- LED ring (math mirror of layout.py) ----
    const ringR = isPump ? PUMP_RING_R : FAN_RING_R;
    const lift = nv.clone().multiplyScalar(isPump ? PUMP_LIFT : FAN_LIFT);
    const n = unit.led_ids.length;
    const dir = unit.flipped ? -1 : 1;
    for (let j = 0; j < n; j++) {
      const a = (unit.rotation_deg * Math.PI / 180) + dir * 2 * Math.PI * j / n;
      const off = u.clone().multiplyScalar(ringR * Math.cos(a))
        .add(v.clone().multiplyScalar(ringR * Math.sin(a))).add(lift);
      const mat = new THREE.MeshBasicMaterial({ color: 0x000000 });
      const led = new THREE.Mesh(g.led, mat);
      led.position.copy(off);
      led.userData.uid = unit.uid;
      led.layers.enable(BLOOM_LAYER);
      group.add(led);
      ledMats.push(mat);

      const haloMat = new THREE.SpriteMaterial({
        map: haloTex, color: 0x000000,
        blending: THREE.AdditiveBlending, depthWrite: false,
        transparent: true, opacity: 0,
      });
      const halo = new THREE.Sprite(haloMat);
      halo.scale.set(22, 22, 1);
      halo.position.copy(off);
      halo.layers.enable(BLOOM_LAYER);
      group.add(halo);
      haloMats.push(haloMat);
      haloSprites.push(halo);
    }

    scene.add(group);
    entries.set(unit.uid, {
      unit, group, tintMats,
      normal: nv.clone(),
      center: new THREE.Vector3(...pos),
      ledStart: ledIndex, ledCount: n,
    });
    ledIndex += n;
  }
  applyTint();
}

// ---------------------------------------------------------------- live frame
let latest = null; // Uint8Array | number[]

export function applyFrame(colors) {
  latest = colors;
  const count = Math.min(ledMats.length, Math.floor(colors.length / 3));
  for (let i = 0; i < count; i++) {
    const r = colors[i * 3] / 255, gg = colors[i * 3 + 1] / 255, b = colors[i * 3 + 2] / 255;
    ledMats[i].color.setRGB(r, gg, b, THREE.SRGBColorSpace);
    const lum = Math.max(r, gg, b);
    haloMats[i].color.setRGB(r * 0.9, gg * 0.9, b * 0.9, THREE.SRGBColorSpace);
    haloMats[i].opacity = lum * 0.7;
    const s = 18 + lum * 26;
    haloSprites[i].scale.set(s, s, 1);
  }
}

export function unitMeanColor(uid) {
  const e = entries.get(uid);
  if (!e || !latest) return null;
  let r = 0, g = 0, b = 0;
  for (let j = 0; j < e.ledCount; j++) {
    const i = (e.ledStart + j) * 3;
    r += latest[i]; g += latest[i + 1]; b += latest[i + 2];
  }
  const n = Math.max(1, e.ledCount);
  return [Math.round(r / n), Math.round(g / n), Math.round(b / n)];
}

// ---------------------------------------------------------------- tinting
export function setHover(uid) {
  if (uid === hoveredUid) return;
  hoveredUid = uid;
  applyTint();
}

export function setSelected(uid) {
  if (uid === selectedUid) return;
  selectedUid = uid;
  applyTint();
}

function applyTint() {
  for (const [uid, e] of entries) {
    const k = uid === selectedUid ? 0.32 : uid === hoveredUid ? 0.15 : 0;
    for (const m of e.tintMats) {
      m.emissive.copy(ACCENT);
      m.emissiveIntensity = 1;
      m.emissive.multiplyScalar(k);
    }
  }
}
