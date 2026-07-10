// Camera rig: bounds-fit framing, named presets, 420ms bezier tweens.
import * as THREE from 'three';

export function cubicBezier(x1, y1, x2, y2) {
  const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
  const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
  const sx = (t) => ((ax * t + bx) * t + cx) * t;
  const sy = (t) => ((ay * t + by) * t + cy) * t;
  const dx = (t) => (3 * ax * t + 2 * bx) * t + cx;
  return (x) => {
    let t = x;
    for (let i = 0; i < 6; i++) {
      const e = sx(t) - x;
      if (Math.abs(e) < 1e-4) break;
      const d = dx(t);
      if (Math.abs(d) < 1e-6) break;
      t -= e / d;
    }
    return sy(Math.min(1, Math.max(0, t)));
  };
}

const EASE = cubicBezier(0.2, 0, 0, 1);
const TWEEN_MS = 420;

export function createRig(camera, controls, caseDims, reducedMotion) {
  const { w, h, d } = caseDims;
  const center = new THREE.Vector3(w / 2, h / 2, d / 2);
  const radius = center.length() * 1.02; // bounding sphere of the box

  function fitDistance(zoom = 1) {
    const fovV = THREE.MathUtils.degToRad(camera.fov);
    const fovH = 2 * Math.atan(Math.tan(fovV / 2) * camera.aspect);
    const f = Math.min(fovV, fovH);
    return (radius / Math.sin(f / 2)) * 0.82 * zoom;
  }

  const PRESETS = {
    iso:   { dir: [0.85, 0.45, 0.52], zoom: 1.0 },
    front: { dir: [1, 0.1, 0.04], zoom: 1.0 },
    side:  { dir: [0.06, 0.1, 1], zoom: 1.0 },
    top:   { dir: [0.04, 1, 0.03], zoom: 1.0 },
    deck:  { dir: [0.9, 0.55, 0.22], zoom: 0.62, target: [w / 2, 40, 360] },
    rear:  { dir: [-1, 0.1, -0.04], zoom: 1.0 },
    left:  { dir: [0.06, 0.1, -1], zoom: 1.0 },
  };

  let anim = null; // { t0, fromPos, toPos, fromTgt, toTgt }

  function flyTo(name) {
    const p = PRESETS[name];
    if (!p) return;
    const tgt = p.target ? new THREE.Vector3(...p.target) : center.clone();
    const dir = new THREE.Vector3(...p.dir).normalize();
    const pos = tgt.clone().add(dir.multiplyScalar(fitDistance(p.zoom)));
    flyToPose(pos, tgt);
  }

  function flyToPose(pos, tgt) {
    if (reducedMotion()) {
      camera.position.copy(pos);
      controls.target.copy(tgt);
      controls.update();
      return;
    }
    anim = {
      t0: performance.now(),
      fromPos: camera.position.clone(), toPos: pos,
      fromTgt: controls.target.clone(), toTgt: tgt,
    };
  }

  function tick(now) {
    if (!anim) return false;
    const t = Math.min(1, (now - anim.t0) / TWEEN_MS);
    const k = EASE(t);
    camera.position.lerpVectors(anim.fromPos, anim.toPos, k);
    controls.target.lerpVectors(anim.fromTgt, anim.toTgt, k);
    controls.update();
    if (t >= 1) anim = null;
    return true;
  }

  function frameInitial() {
    const p = PRESETS.iso;
    const dir = new THREE.Vector3(...p.dir).normalize();
    camera.position.copy(center).add(dir.multiplyScalar(fitDistance(1)));
    controls.target.copy(center);
    controls.update();
  }

  return { flyTo, flyToPose, tick, frameInitial, presets: Object.keys(PRESETS), center };
}
