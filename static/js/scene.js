// Scene: renderer, selective bloom, case-shell environment, grid,
// axis triad + view cube corner gizmos.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

export const BLOOM_LAYER = 1;

const VOID = 0x08090c;

export function createViewport(canvas) {
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  } catch (cause) {
    const error = new Error('Could not create the preview renderer.', { cause });
    error.name = 'AuroraRendererError';
    throw error;
  }
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.toneMapping = THREE.NoToneMapping;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(VOID);
  scene.fog = new THREE.Fog(VOID, 1400, 3400);

  const camera = new THREE.PerspectiveCamera(35, 1, 1, 8000);
  camera.position.set(900, 620, 1000);

  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.maxPolarAngle = Math.PI * 0.72;
  controls.minDistance = 220;
  controls.maxDistance = 3200;

  scene.add(new THREE.AmbientLight(0x9aabc0, 0.85));
  scene.add(new THREE.HemisphereLight(0x2c3a4d, 0x0a0c10, 0.65));
  const key = new THREE.DirectionalLight(0xdfe8f2, 0.9);
  key.position.set(700, 900, 500);
  scene.add(key);
  const fill = new THREE.DirectionalLight(0x7688a0, 0.35);
  fill.position.set(-500, 300, -600);
  scene.add(fill);
  // interior lamp so unit geometry reads inside the shell
  const inner = new THREE.PointLight(0xb8c6d8, 55000, 1600, 2);
  inner.position.set(230, 320, 340);
  scene.add(inner);

  // ---- selective bloom: bloom pass sees only BLOOM_LAYER objects ----------
  const size = new THREE.Vector2(2, 2);
  const bloomComposer = new EffectComposer(renderer);
  bloomComposer.renderToScreen = false;
  bloomComposer.addPass(new RenderPass(scene, camera));
  const bloomPass = new UnrealBloomPass(size, 1.25, 0.55, 0.0);
  bloomComposer.addPass(bloomPass);

  const finalRT = new THREE.WebGLRenderTarget(2, 2, {
    type: THREE.HalfFloatType, samples: 4,
  });
  const finalComposer = new EffectComposer(renderer, finalRT);
  finalComposer.addPass(new RenderPass(scene, camera));
  const mixPass = new ShaderPass(new THREE.ShaderMaterial({
    uniforms: {
      baseTexture: { value: null },
      bloomTexture: { value: bloomComposer.renderTarget2.texture },
    },
    vertexShader: /* glsl */`
      varying vec2 vUv;
      void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
    fragmentShader: /* glsl */`
      uniform sampler2D baseTexture; uniform sampler2D bloomTexture; varying vec2 vUv;
      void main(){ gl_FragColor = texture2D(baseTexture, vUv) + texture2D(bloomTexture, vUv); }`,
  }), 'baseTexture');
  finalComposer.addPass(mixPass);
  finalComposer.addPass(new OutputPass());

  const bloomTest = new THREE.Layers();
  bloomTest.set(BLOOM_LAYER);
  const darkMesh = new THREE.MeshBasicMaterial({ color: 0x000000 });
  const stash = new Map();
  const black = new THREE.Color(0x000000);
  const bgKeep = new THREE.Color(VOID);

  function darken(obj) {
    if ((obj.isMesh || obj.isLine || obj.isPoints || obj.isSprite) && !bloomTest.test(obj.layers)) {
      stash.set(obj, obj.material);
      obj.material = darkMesh;
      if (obj.isSprite) obj.visible = false; // sprites can't take mesh material
    }
  }
  function restore() {
    for (const [obj, mat] of stash) { obj.material = mat; obj.visible = true; }
    stash.clear();
  }

  // ---- corner gizmos -------------------------------------------------------
  const triad = makeTriad();
  const cube = makeViewCube();

  let cssW = 2, cssH = 2;
  let gizmosOn = true;

  function render() {
    const fog = scene.fog;
    scene.fog = null;
    scene.background = black;
    scene.traverse(darken);
    bloomComposer.render();
    restore();
    scene.background = bgKeep;
    scene.fog = fog;
    finalComposer.render();

    // gizmos on top, direct to screen
    if (!gizmosOn) return;
    renderer.autoClear = false;
    renderer.clearDepth();
    const inv = camera.quaternion.clone().invert();
    triad.group.quaternion.copy(inv);
    cube.mesh.quaternion.copy(inv);
    renderer.setScissorTest(true);
    const tr = triadRect(); // bottom-left
    renderer.setViewport(tr.x, tr.y, tr.w, tr.h);
    renderer.setScissor(tr.x, tr.y, tr.w, tr.h);
    renderer.render(triad.scene, triad.camera);
    const cr = cubeRect(); // top-right
    renderer.setViewport(cr.x, cr.y, cr.w, cr.h);
    renderer.setScissor(cr.x, cr.y, cr.w, cr.h);
    renderer.render(cube.scene, cube.camera);
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, cssW, cssH);
    renderer.autoClear = true;
  }

  function triadRect() { return { x: 10, y: 10, w: 84, h: 84 }; }
  function cubeRect() { return { x: cssW - 102, y: cssH - 102, w: 92, h: 92 }; }

  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    cssW = Math.max(2, rect.width);
    cssH = Math.max(2, rect.height);
    renderer.setSize(cssW, cssH, false);
    camera.aspect = cssW / cssH;
    camera.updateProjectionMatrix();
    bloomComposer.setSize(cssW, cssH);
    finalComposer.setSize(cssW, cssH);
  }

  // view-cube picking: returns preset name or null. y is CSS px from TOP.
  const cubeRay = new THREE.Raycaster();
  function cubePick(px, py) {
    const cr = cubeRect();
    const yUp = cssH - py; // rects are GL bottom-origin
    if (px < cr.x || px > cr.x + cr.w || yUp < cr.y || yUp > cr.y + cr.h) return null;
    const nx = ((px - cr.x) / cr.w) * 2 - 1;
    const ny = ((yUp - cr.y) / cr.h) * 2 - 1;
    cubeRay.setFromCamera(new THREE.Vector2(nx, ny), cube.camera);
    const hit = cubeRay.intersectObject(cube.mesh, false)[0];
    if (!hit) return 'none'; // inside rect but no face
    return cube.faces[hit.face.materialIndex];
  }
  function cubeHover(name) { cube.setHover(name); }

  function setGizmos(on) { gizmosOn = on; }

  return {
    renderer, scene, camera, controls, render, resize,
    cubePick, cubeHover, bloomPass, setGizmos,
  };
}

// ---------------------------------------------------------------- gizmos
function textSprite(text, color, px = 22) {
  const c = document.createElement('canvas');
  c.width = 64; c.height = 64;
  const g = c.getContext('2d');
  g.font = `600 ${px}px ui-monospace, Consolas, monospace`;
  g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillStyle = color;
  g.fillText(text, 32, 34);
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({
    map: new THREE.CanvasTexture(c), transparent: true, depthTest: false,
  }));
  sp.scale.set(0.42, 0.42, 1);
  return sp;
}

function makeTriad() {
  const scene = new THREE.Scene();
  const camera = new THREE.OrthographicCamera(-1.5, 1.5, 1.5, -1.5, 0.1, 10);
  camera.position.z = 5;
  const group = new THREE.Group();
  const axes = [
    [[1, 0, 0], '#b3bdcb', 'X'],
    [[0, 1, 0], '#7c8798', 'Y'],
    [[0, 0, 1], '#555f6e', 'Z'],
  ];
  const up = new THREE.Vector3(0, 1, 0);
  for (const [dir, color, label] of axes) {
    const v = new THREE.Vector3(...dir);
    const shaft = new THREE.Mesh(
      new THREE.CylinderGeometry(0.03, 0.03, 1, 6),
      new THREE.MeshBasicMaterial({ color }));
    shaft.position.copy(v).multiplyScalar(0.5);
    shaft.quaternion.setFromUnitVectors(up, v);
    group.add(shaft);
    const sp = textSprite(label, color);
    sp.position.copy(v).multiplyScalar(1.24);
    group.add(sp);
  }
  scene.add(group);
  return { scene, camera, group };
}

function cubeFaceTexture(label, hover) {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  g.fillStyle = hover ? '#1a222e' : '#12161e';
  g.fillRect(0, 0, 128, 128);
  g.strokeStyle = '#262e3a';
  g.lineWidth = 2;
  g.strokeRect(1, 1, 126, 126);
  g.font = '600 19px ui-monospace, Consolas, monospace';
  g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillStyle = hover ? '#55e6c8' : '#6b7686';
  g.fillText(label, 64, 66);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function makeViewCube() {
  const scene = new THREE.Scene();
  const camera = new THREE.OrthographicCamera(-1.35, 1.35, 1.35, -1.35, 0.1, 10);
  camera.position.z = 5;
  // BoxGeometry material order: +x -x +y -y +z -z
  const labels = ['GLASS', 'REAR', 'ROOF', 'DECK', 'RIGHT', 'LEFT'];
  const faces = ['front', 'rear', 'top', 'deck', 'side', 'left'];
  const base = labels.map((l) => new THREE.MeshBasicMaterial({ map: cubeFaceTexture(l, false) }));
  const hov = labels.map((l) => new THREE.MeshBasicMaterial({ map: cubeFaceTexture(l, true) }));
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(1.55, 1.55, 1.55), base.slice());
  scene.add(mesh);
  let hovered = -1;
  function setHover(name) {
    const idx = faces.indexOf(name);
    if (idx === hovered) return;
    if (hovered >= 0) mesh.material[hovered] = base[hovered];
    hovered = idx;
    if (idx >= 0) mesh.material[idx] = hov[idx];
  }
  return { scene, camera, mesh, faces, setHover };
}

// ---------------------------------------------------------------- environment
export function buildEnvironment(scene, caseDims) {
  const { w, h, d } = caseDims;   // 300 x 500 x 520
  const env = new THREE.Group();
  env.name = 'environment';

  // ground + contact shadow + mm grid
  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(9000, 9000),
    new THREE.MeshBasicMaterial({ color: 0x090b0f }));
  ground.rotation.x = -Math.PI / 2;
  ground.position.set(w / 2, -1.2, d / 2);
  env.add(ground);

  const shadowC = document.createElement('canvas');
  shadowC.width = shadowC.height = 256;
  const sg = shadowC.getContext('2d');
  const grad = sg.createRadialGradient(128, 128, 30, 128, 128, 128);
  grad.addColorStop(0, 'rgba(0,0,0,0.62)');
  grad.addColorStop(0.7, 'rgba(0,0,0,0.28)');
  grad.addColorStop(1, 'rgba(0,0,0,0)');
  sg.fillStyle = grad;
  sg.fillRect(0, 0, 256, 256);
  const shadow = new THREE.Mesh(
    new THREE.PlaneGeometry(w * 2.1, d * 1.75),
    new THREE.MeshBasicMaterial({
      map: new THREE.CanvasTexture(shadowC), transparent: true, depthWrite: false,
    }));
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.set(w / 2, -0.7, d / 2);
  env.add(shadow);

  const grid = new THREE.Mesh(
    new THREE.PlaneGeometry(4200, 4200),
    new THREE.ShaderMaterial({
      transparent: true, depthWrite: false,
      uniforms: { uCenter: { value: new THREE.Vector2(w / 2, d / 2) } },
      vertexShader: /* glsl */`
        varying vec3 vW;
        void main(){ vW = (modelMatrix * vec4(position,1.0)).xyz;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
      fragmentShader: /* glsl */`
        varying vec3 vW; uniform vec2 uCenter;
        float gline(vec2 p, float s, float hw){
          vec2 g = abs(fract(p/s - 0.5) - 0.5) * s;
          return 1.0 - smoothstep(hw, hw + 1.4, min(g.x, g.y)); }
        void main(){
          vec2 p = vW.xz;
          float minor = gline(p, 50.0, 0.55);
          float major = gline(p, 250.0, 0.85);
          float fade = 1.0 - smoothstep(300.0, 1600.0, length(p - uCenter));
          float a = max(minor * 0.16, major * 0.34) * fade;
          if (a < 0.004) discard;
          gl_FragColor = vec4(vec3(0.15, 0.19, 0.25), a); }`,
    }));
  grid.rotation.x = -Math.PI / 2;
  grid.position.set(w / 2, -0.2, d / 2);
  env.add(grid);

  // chassis edges
  const edges = new THREE.LineSegments(
    new THREE.EdgesGeometry(new THREE.BoxGeometry(w, h, d)),
    new THREE.LineBasicMaterial({ color: 0x36414f }));
  edges.position.set(w / 2, h / 2, d / 2);
  env.add(edges);

  // opaque walls: motherboard side (x0), rear (z0), PSU-chamber divider
  const wallMat = new THREE.MeshStandardMaterial({
    color: 0x141a24, roughness: 0.85, metalness: 0.2, side: THREE.DoubleSide,
  });
  const moboWall = new THREE.Mesh(new THREE.PlaneGeometry(d, h), wallMat);
  moboWall.rotation.y = Math.PI / 2;
  moboWall.position.set(0.6, h / 2, d / 2);
  env.add(moboWall);

  const rear = new THREE.Mesh(new THREE.PlaneGeometry(w, h), wallMat);
  rear.position.set(w / 2, h / 2, 0.6);
  env.add(rear);

  const divider = new THREE.Mesh(new THREE.PlaneGeometry(w - 4, h - 8), new THREE.MeshStandardMaterial({
    color: 0x11161f, roughness: 0.9, metalness: 0.15, side: THREE.DoubleSide,
  }));
  divider.position.set(w / 2, h / 2, 170);
  env.add(divider);

  // motherboard slab on the x0 wall (pump mounts to it)
  const mobo = new THREE.Mesh(
    new THREE.BoxGeometry(6, 262, 262),
    new THREE.MeshStandardMaterial({ color: 0x10141c, roughness: 0.7, metalness: 0.25 }));
  mobo.position.set(11, 315, 330);
  env.add(mobo);

  // floor deck plate over the main chamber
  const deckTex = deckTexture();
  const deck = new THREE.Mesh(
    new THREE.BoxGeometry(w - 8, 10, d - 178),
    new THREE.MeshStandardMaterial({
      color: 0xffffff, map: deckTex, roughness: 0.55, metalness: 0.5,
    }));
  deck.position.set(w / 2, 5, 170 + (d - 178) / 2 + 4);
  env.add(deck);

  // roof radiator body + end tanks + hoses
  const radMat = new THREE.MeshStandardMaterial({
    color: 0xffffff, map: finTexture(), roughness: 0.75, metalness: 0.35,
  });
  const rad = new THREE.Mesh(new THREE.BoxGeometry(126, 9, 340), radMat);
  rad.position.set(w / 2, h - 5.5, 344);
  env.add(rad);
  const tankMat = new THREE.MeshStandardMaterial({ color: 0x11151d, roughness: 0.5, metalness: 0.45 });
  for (const z of [180, 508]) {
    const tank = new THREE.Mesh(new THREE.BoxGeometry(126, 17, 30), tankMat);
    tank.position.set(w / 2, h - 9.5, z);
    env.add(tank);
  }
  const hoseMat = new THREE.MeshStandardMaterial({ color: 0x0b0d12, roughness: 0.9, metalness: 0.05 });
  for (const dz of [-9, 9]) {
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(55, 352, 330 + dz),
      new THREE.Vector3(64, 420, 312 + dz * 1.4),
      new THREE.Vector3(96, 468, 288 + dz * 1.8),
      new THREE.Vector3(118, 486, 262 + dz * 2.2),
    ]);
    const hose = new THREE.Mesh(new THREE.TubeGeometry(curve, 24, 5.5, 10), hoseMat);
    env.add(hose);
  }

  // glass long face (x+) with fresnel edge
  const glass = new THREE.Mesh(
    new THREE.PlaneGeometry(d, h),
    new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, side: THREE.DoubleSide,
      uniforms: {},
      vertexShader: /* glsl */`
        varying vec3 vN; varying vec3 vP;
        void main(){
          vN = normalize(mat3(modelMatrix) * normal);
          vP = (modelMatrix * vec4(position,1.0)).xyz;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
      fragmentShader: /* glsl */`
        varying vec3 vN; varying vec3 vP;
        void main(){
          vec3 V = normalize(cameraPosition - vP);
          float f = pow(1.0 - abs(dot(V, normalize(vN))), 3.0);
          vec3 col = mix(vec3(0.05,0.065,0.08), vec3(0.32,0.42,0.48), f);
          gl_FragColor = vec4(col, 0.06 + 0.32 * f); }`,
    }));
  glass.rotation.y = Math.PI / 2;
  glass.position.set(w, h / 2, d / 2);
  glass.renderOrder = 4;
  env.add(glass);

  // perforated mesh: right short end (z+) and roof
  const meshMat = new THREE.MeshStandardMaterial({
    color: 0x1a202b, roughness: 0.7, metalness: 0.4,
    alphaMap: perfTexture(), transparent: true, depthWrite: false,
    side: THREE.DoubleSide, alphaTest: 0.15,
  });
  meshMat.alphaMap.repeat.set(10, 16);
  const end = new THREE.Mesh(new THREE.PlaneGeometry(w, h), meshMat);
  end.position.set(w / 2, h / 2, d);
  end.renderOrder = 3;
  env.add(end);

  const roofMat = meshMat.clone();
  roofMat.alphaMap = meshMat.alphaMap.clone();
  roofMat.alphaMap.repeat.set(10, 17);
  const roof = new THREE.Mesh(new THREE.PlaneGeometry(w, d), roofMat);
  roof.rotation.x = Math.PI / 2;
  roof.position.set(w / 2, h, d / 2);
  roof.renderOrder = 3;
  env.add(roof);

  // ghosted orientation labels
  env.add(label('GLASS', [w + 1.5, h * 0.55, d / 2], 'y+90'));
  env.add(label('ROOF', [w / 2, h + 1.5, d / 2], 'x-90'));
  env.add(label('DECK', [w / 2, 11.2, 208], 'x-90'));
  env.add(label('RIGHT END', [w / 2, h * 0.55, d + 1.5], 'none'));

  scene.add(env);
  return env;
}

function label(text, pos, rot) {
  const c = document.createElement('canvas');
  c.width = 512; c.height = 96;
  const g = c.getContext('2d');
  g.font = '600 44px system-ui, "Segoe UI", sans-serif';
  try { g.letterSpacing = '14px'; } catch { /* older canvas */ }
  g.textAlign = 'center'; g.textBaseline = 'middle';
  g.fillStyle = '#94a6bd';
  g.fillText(text, 256, 52);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  const m = new THREE.Mesh(
    new THREE.PlaneGeometry(200, 37.5),
    new THREE.MeshBasicMaterial({
      map: tex, transparent: true, opacity: 0.2, depthWrite: false, side: THREE.DoubleSide,
    }));
  m.position.set(...pos);
  if (rot === 'y+90') m.rotation.y = Math.PI / 2;
  if (rot === 'x-90') m.rotation.x = -Math.PI / 2;
  m.renderOrder = 5;
  return m;
}

function perfTexture() {
  // white = solid, black = hole (alphaMap)
  const c = document.createElement('canvas');
  c.width = c.height = 96;
  const g = c.getContext('2d');
  g.fillStyle = '#ffffff';
  g.fillRect(0, 0, 96, 96);
  g.fillStyle = '#000000';
  const cell = 16;
  for (let y = 0; y < 6; y++) {
    for (let x = 0; x < 6; x++) {
      const ox = (y % 2) * cell / 2;
      g.beginPath();
      g.arc(x * cell + cell / 2 + ox, y * cell + cell / 2, 5.2, 0, Math.PI * 2);
      g.fill();
    }
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  return t;
}

function deckTexture() {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d');
  g.fillStyle = '#141922';
  g.fillRect(0, 0, 128, 128);
  g.strokeStyle = '#10141b';
  g.lineWidth = 3;
  for (let i = -128; i < 256; i += 22) {
    g.beginPath(); g.moveTo(i, 0); g.lineTo(i + 128, 128); g.stroke();
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(3, 4);
  return t;
}

function finTexture() {
  const c = document.createElement('canvas');
  c.width = 128; c.height = 16;
  const g = c.getContext('2d');
  g.fillStyle = '#0e1219';
  g.fillRect(0, 0, 128, 16);
  g.strokeStyle = '#1b212c';
  g.lineWidth = 1;
  for (let x = 0; x < 128; x += 4) {
    g.beginPath(); g.moveTo(x + 0.5, 0); g.lineTo(x + 0.5, 16); g.stroke();
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(6, 1);
  return t;
}
