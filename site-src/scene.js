// The freight yard behind the home page. Everything is modelled in code, so there are no 3D
// files to download. `t` is where the reader is: 0 is the hero, 1 to 5 are the five steps.
import {
  ACESFilmicToneMapping, BackSide, BoxGeometry, BufferAttribute, BufferGeometry, CanvasTexture, Color,
  CylinderGeometry, DirectionalLight, DoubleSide, FrontSide, Group, LatheGeometry, MathUtils, Mesh,
  MeshBasicMaterial, MeshPhysicalMaterial, MeshStandardMaterial, PCFShadowMap,
  PerspectiveCamera, PlaneGeometry, PMREMGenerator, PointLight, RepeatWrapping, Scene,
  SplineCurve,
  ShadowMaterial, SphereGeometry, SpotLight, SRGBColorSpace, Vector2, Vector3, WebGLRenderer,
} from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";

const { clamp, lerp, smoothstep } = MathUtils;
const during = (t, a, b) => smoothstep(t, a, b);

// A fixed seed, so the scuffs and grain are the same on every visit.
let seed = 7;
const random = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;

function texture(w, h, draw, { colour = true, repeat } = {}) {
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  draw(canvas.getContext("2d"), w, h);
  const map = new CanvasTexture(canvas);
  if (colour) map.colorSpace = SRGBColorSpace;
  if (repeat) {
    map.wrapS = map.wrapT = RepeatWrapping;
    map.repeat.set(...repeat);
  }
  map.anisotropy = 8;
  return map;
}

function paint(ctx, w, h, base) {
  ctx.fillStyle = base;
  ctx.fillRect(0, 0, w, h);
  // Rain streaks, then dust collected along the bottom edge.
  for (let i = 0; i < 90; i++) {
    const x = random() * w;
    const top = random() * h * 0.5;
    const streak = ctx.createLinearGradient(0, top, 0, top + h * 0.6);
    streak.addColorStop(0, `rgba(4,30,25,${0.05 + random() * 0.1})`);
    streak.addColorStop(1, "rgba(4,30,25,0)");
    ctx.fillStyle = streak;
    ctx.fillRect(x, top, 1 + random() * 6, h * 0.6);
  }
  const dust = ctx.createLinearGradient(0, h * 0.72, 0, h);
  dust.addColorStop(0, "rgba(150,140,115,0)");
  dust.addColorStop(1, "rgba(120,108,82,.38)");
  ctx.fillStyle = dust;
  ctx.fillRect(0, h * 0.72, w, h * 0.28);
  // Chips where other boxes have knocked it.
  for (let i = 0; i < 46; i++) {
    ctx.fillStyle = random() > 0.55 ? "rgba(96,58,36,.6)" : "rgba(210,232,225,.32)";
    ctx.fillRect(random() * w, random() * h, 1 + random() * 7, 1 + random() * 3);
  }
}

function wood(light, dark) {
  return texture(256, 256, (ctx, w, h) => {
    ctx.fillStyle = light;
    ctx.fillRect(0, 0, w, h);
    for (let i = 0; i < 130; i++) {
      ctx.strokeStyle = dark;
      ctx.globalAlpha = 0.05 + random() * 0.2;
      ctx.lineWidth = 0.6 + random() * 2.2;
      const y = random() * h;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.bezierCurveTo(w * 0.3, y + random() * 12 - 6, w * 0.6, y + random() * 12 - 6, w, y);
      ctx.stroke();
    }
  });
}

// A folded steel sheet: flat, slope, flat, slope. Real vertices rather than a bump map, so the
// folds catch the light and break up the lettering the way they do on a real container.
function corrugated(length, height, folds, depth) {
  const profile = [];
  const pitch = length / folds;
  for (let i = 0; i < folds; i++) {
    const x = i * pitch;
    profile.push([x, 0], [x + pitch * 0.32, 0], [x + pitch * 0.5, -depth], [x + pitch * 0.82, -depth]);
  }
  profile.push([length, 0]);
  const position = [];
  const uv = [];
  for (let i = 0; i < profile.length - 1; i++) {
    const [x0, z0] = profile[i];
    const [x1, z1] = profile[i + 1];
    for (const [x, y, z] of [
      [x0, 0, z0], [x1, 0, z1], [x1, height, z1], [x0, 0, z0], [x1, height, z1], [x0, height, z0],
    ]) {
      position.push(x - length / 2, y, z);
      uv.push(x / length, y / height);
    }
  }
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new BufferAttribute(new Float32Array(position), 3));
  geometry.setAttribute("uv", new BufferAttribute(new Float32Array(uv), 2));
  geometry.computeVertexNormals();
  return geometry;
}

function mesh(geometry, material, x = 0, y = 0, z = 0) {
  const m = new Mesh(geometry, material);
  m.position.set(x, y, z);
  m.castShadow = m.receiveShadow = true;
  return m;
}
const box = (w, h, d, material, x, y, z) => mesh(new BoxGeometry(w, h, d), material, x, y, z);

/* The model. A cast block with a decision tree inlaid on its faces, since tabular models are
   what Verity takes today. */
const BLOCK = 0.62;
function buildBlock({ shell, line, label }) {
  const group = new Group();
  group.add(mesh(new RoundedBoxGeometry(BLOCK, BLOCK, BLOCK, 5, 0.055), shell));
  const face = texture(512, 512, (ctx, w) => {
    ctx.strokeStyle = ctx.fillStyle = line;
    ctx.lineWidth = 13;
    ctx.lineCap = "round";
    const nodes = [[256, 110], [146, 236], [366, 236], [86, 366], [206, 366], [366, 366]];
    for (const [a, b] of [[0, 1], [0, 2], [1, 3], [1, 4], [2, 5]]) {
      ctx.beginPath();
      ctx.moveTo(...nodes[a]);
      ctx.lineTo(...nodes[b]);
      ctx.stroke();
    }
    nodes.forEach(([x, y], i) => {
      ctx.beginPath();
      ctx.arc(x, y, i === 0 ? 36 : 28, 0, Math.PI * 2);
      ctx.fill();
    });
    ctx.font = "600 50px 'IBM Plex Sans', sans-serif";
    ctx.textAlign = "right";
    ctx.fillText(label, w - 46, w - 44);
  });
  const inlay = new MeshStandardMaterial({ map: face, transparent: true, roughness: 0.35, metalness: 0.2 });
  const plane = new PlaneGeometry(BLOCK * 0.9, BLOCK * 0.9);
  for (const turn of [0, 1, 2, 3]) {
    const side = new Mesh(plane, inlay);
    side.rotation.y = (turn * Math.PI) / 2;
    side.position.set(Math.sin(side.rotation.y), 0, Math.cos(side.rotation.y)).multiplyScalar(BLOCK / 2 + 0.001);
    side.receiveShadow = true;
    group.add(side);
  }
  return group;
}

function buildPallet(timber) {
  const group = new Group();
  for (let i = 0; i < 6; i++) {
    const plank = timber.clone();
    plank.color.setScalar(0.82 + random() * 0.22);
    group.add(box(1.15, 0.035, 0.145, plank, 0, 0.172, -0.45 + i * 0.18));
  }
  for (const x of [-0.5, 0, 0.5]) {
    group.add(box(0.11, 0.1, 1.05, timber, x, 0.105, 0));
    group.add(box(0.13, 0.03, 1.05, timber, x, 0.025, 0));
  }
  return group;
}

function buildScanner(steel, dark) {
  const group = new Group();
  for (const z of [-0.72, 0.72]) {
    group.add(box(0.12, 1.42, 0.12, dark, 0, 0.71, z));
    group.add(box(0.36, 0.05, 0.24, steel, 0, 0.025, z));
  }
  group.add(box(0.15, 0.15, 1.6, dark, 0, 1.46, 0));
  const glow = new MeshStandardMaterial({ color: 0x0b3a30, emissive: 0x3df0c4, emissiveIntensity: 0 });
  group.add(box(0.035, 0.02, 1.24, glow, 0, 1.377, 0));
  for (const z of [-0.655, 0.655]) group.add(box(0.035, 1.1, 0.012, glow, 0, 0.78, z));
  const curtain = new MeshBasicMaterial({
    color: 0x10b48c, transparent: true, opacity: 0, side: DoubleSide, depthWrite: false,
  });
  const sheet = new Mesh(new PlaneGeometry(1.3, 1.17), curtain);
  sheet.rotation.y = Math.PI / 2;
  sheet.position.y = 0.79;
  group.add(sheet);
  const lamp = new PointLight(0x2ff0bd, 0, 2.4, 1.6);
  lamp.position.y = 1.2;
  group.add(lamp);
  return { group, glow, curtain, lamp };
}

function buildStamp(steel) {
  const group = new Group();
  const walnut = new MeshPhysicalMaterial({
    map: wood("#8a5230", "#3a1c0c"), roughness: 0.42, clearcoat: 0.6, clearcoatRoughness: 0.25,
  });
  const profile = [
    [0, 0.1], [0.075, 0.1], [0.07, 0.17], [0.052, 0.27], [0.055, 0.35], [0.1, 0.44], [0.128, 0.53],
    [0.118, 0.62], [0.07, 0.68], [0, 0.695],
  ].map(([x, y]) => new Vector2(x, y));
  group.add(mesh(new LatheGeometry(new SplineCurve(profile).getPoints(60), 56), walnut));
  group.add(mesh(new CylinderGeometry(0.088, 0.088, 0.03, 32), steel, 0, 0.115, 0));
  group.add(mesh(new RoundedBoxGeometry(0.46, 0.075, 0.46, 3, 0.016), walnut, 0, 0.063, 0));
  group.add(box(0.42, 0.026, 0.42, new MeshStandardMaterial({ color: 0x14705c, roughness: 0.9 }), 0, 0.013, 0));
  return group;
}

function buildRack(steel, timber) {
  const group = new Group();
  for (const x of [-1.2, 1.2]) for (const z of [-0.36, 0.36]) group.add(box(0.065, 1.75, 0.065, steel, x, 0.875, z));
  for (const y of [0.22, 1.02]) {
    group.add(box(2.42, 0.035, 0.74, timber, 0, y, 0));
    for (const z of [-0.37, 0.37]) group.add(box(2.42, 0.085, 0.035, steel, 0, y - 0.045, z));
  }
  return group;
}

const L = 3.7, H = 1.62, W = 1.56;
function buildContainer(dark) {
  const group = new Group();
  const base = "#1f8a72";
  const frame = new MeshStandardMaterial({ color: 0x125c4c, roughness: 0.5, metalness: 0.35 });
  const sheet = (letters) =>
    new MeshStandardMaterial({
      roughness: 0.5, metalness: 0.3, side: letters ? FrontSide : DoubleSide,
      map: texture(2048, 896, (ctx, w, h) => {
        paint(ctx, w, h, base);
        if (!letters) return;
        ctx.fillStyle = "rgba(240,250,246,.95)";
        ctx.font = "700 440px 'IBM Plex Sans Condensed', 'Arial Narrow', sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("VERITY", w / 2, h * 0.5, w * 0.84);
      }),
    });
  const wall = corrugated(L - 0.12, H - 0.2, 21, 0.02);
  const left = mesh(wall, sheet(true), 0, 0.14, W / 2 - 0.012);
  const right = mesh(wall, sheet(true), 0, 0.14, -W / 2 + 0.012);
  right.rotation.y = Math.PI;
  const plain = sheet(false);
  const back = mesh(corrugated(W - 0.1, H - 0.2, 7, 0.045), plain, -L / 2 + 0.03, 0.14, 0);
  back.rotation.y = -Math.PI / 2;
  const roof = mesh(corrugated(L - 0.1, W - 0.08, 17, 0.025), plain, 0, H - 0.02, W / 2 - 0.04);
  roof.rotation.x = -Math.PI / 2;
  group.add(left, right, back, roof);
  // The same two walls from the inside, without the lettering.
  const lining = new MeshStandardMaterial({ color: 0x2c8b75, roughness: 0.7, metalness: 0.2, side: BackSide });
  for (const outer of [left, right]) {
    const inner = new Mesh(wall, lining);
    inner.position.copy(outer.position);
    inner.rotation.copy(outer.rotation);
    inner.receiveShadow = true;
    group.add(inner);
  }

  for (const z of [-W / 2, W / 2]) {
    group.add(box(L, 0.1, 0.075, frame, 0, H - 0.04, z), box(L, 0.13, 0.075, frame, 0, 0.09, z));
    for (const x of [-L / 2, L / 2]) {
      group.add(box(0.1, H, 0.1, frame, x, H / 2, z));
      for (const y of [0.055, H - 0.02]) group.add(box(0.145, 0.115, 0.13, frame, x, y, z));
    }
  }
  for (const x of [-L / 2, L / 2]) {
    group.add(box(0.09, 0.1, W, frame, x, H - 0.04, 0), box(0.09, 0.12, W, frame, x, 0.09, 0));
  }
  const floor = new MeshStandardMaterial({ map: wood("#a37b50", "#5a3a1e"), roughness: 0.8 });
  group.add(box(L - 0.1, 0.03, W - 0.08, floor, 0, 0.15, 0));

  const zinc = new MeshStandardMaterial({ color: 0xc3ccc9, roughness: 0.32, metalness: 0.9 });
  const doors = [-1, 1].map((side) => {
    const hinge = new Group();
    hinge.position.set(L / 2 + 0.03, 0.16, side * (W / 2 - 0.055));
    const dw = W / 2 - 0.06, dh = H - 0.27;
    const panel = mesh(corrugated(dw - 0.08, dh - 0.08, 4, 0.03), plain, 0.026, 0.04, (-side * dw) / 2);
    panel.rotation.y = Math.PI / 2;
    hinge.add(panel);
    hinge.add(box(0.045, 0.06, dw, frame, 0, 0.03, (-side * dw) / 2), box(0.045, 0.06, dw, frame, 0, dh - 0.03, (-side * dw) / 2));
    hinge.add(box(0.045, dh, 0.05, frame, 0, dh / 2, -side * 0.025), box(0.045, dh, 0.05, frame, 0, dh / 2, -side * (dw - 0.025)));
    for (const at of [0.32, 0.76]) {
      const z = -side * dw * at;
      hinge.add(mesh(new CylinderGeometry(0.014, 0.014, dh + 0.05, 12), zinc, 0.066, dh / 2, z));
      for (const y of [0.09, 0.5, dh - 0.09]) hinge.add(box(0.045, 0.05, 0.075, zinc, 0.05, y, z));
      hinge.add(box(0.018, 0.03, 0.22, zinc, 0.092, 0.55, z + side * 0.09));
    }
    group.add(hinge);
    return { hinge, side };
  });

  const lens = new MeshStandardMaterial({ color: 0x1b5a49, emissive: 0x35f0b8, emissiveIntensity: 0, roughness: 0.25 });
  group.add(mesh(new CylinderGeometry(0.075, 0.09, 0.05, 24), dark, L / 2 - 0.12, H + 0.035, W / 2 - 0.14));
  const dome = mesh(new SphereGeometry(0.066, 24, 16, 0, Math.PI * 2, 0, Math.PI / 2), lens, L / 2 - 0.12, H + 0.06, W / 2 - 0.14);
  dome.scale.y = 1.35;
  dome.castShadow = false;
  const beacon = new PointLight(0x35f0b8, 0, 5, 1.8);
  beacon.position.set(L / 2 - 0.02, H + 0.3, W / 2 - 0.1);
  group.add(dome, beacon);
  return { group, doors, lens, beacon };
}

// Where the camera rests at each step: position, what it looks at, and how much further back it
// stands on a phone, where the picture is tall rather than wide.
const SHOTS = [
  [[-2.7, 2.15, 6.9], [1.15, 0.7, -0.5], 1.5],
  [[-2.0, 1.75, 3.5], [0, 0.72, 0], 1.12],
  [[-1.35, 1.95, 3.1], [0, 0.85, 0], 1.12],
  [[-7.35, 1.8, 3.9], [-8.1, 0.95, -1.4], 1.2],
  [[-0.75, 1.75, 5.6], [2.05, 0.78, -0.7], 1.3],
  [[-1.5, 1.15, 6.0], [2.05, 0.95, -0.9], 1.35],
].map(([from, at, back]) => [new Vector3(...from), new Vector3(...at), back]);

export function createYard(canvas) {
  const renderer = new WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = PCFShadowMap;

  const scene = new Scene();
  const pmrem = new PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.03).texture;
  pmrem.dispose();
  const camera = new PerspectiveCamera(32, 1, 0.1, 60);

  const sun = new DirectionalLight(0xfff3df, 2.6);
  sun.position.set(-4.5, 7.5, 5);
  sun.castShadow = true;
  sun.shadow.mapSize.set(3072, 2048);
  Object.assign(sun.shadow.camera, { left: -10, right: 6, top: 5, bottom: -5, near: 1, far: 26 });
  sun.shadow.bias = -0.0004;
  sun.shadow.normalBias = 0.02;
  sun.shadow.radius = 5;
  scene.add(sun);
  const flood = new SpotLight(0xffd9a0, 0, 12, 0.62, 0.7, 1.4);
  flood.position.set(0.2, 4.4, 3.4);
  flood.target.position.set(2.1, 0.5, -0.2);
  scene.add(flood, flood.target);

  const ground = new Mesh(new PlaneGeometry(40, 40), new ShadowMaterial({ opacity: 0.26, color: 0x06241d }));
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  scene.add(ground);

  const pool = new Mesh(
    new PlaneGeometry(9, 9),
    new MeshBasicMaterial({
      transparent: true, opacity: 0, depthWrite: false,
      map: texture(256, 256, (ctx, w) => {
        const glow = ctx.createRadialGradient(w / 2, w / 2, 0, w / 2, w / 2, w / 2);
        glow.addColorStop(0, "rgba(255,214,150,.55)");
        glow.addColorStop(0.45, "rgba(190,190,130,.17)");
        glow.addColorStop(1, "rgba(120,170,130,0)");
        ctx.fillStyle = glow;
        ctx.fillRect(0, 0, w, w);
      }),
    }),
  );
  pool.rotation.x = -Math.PI / 2;
  pool.position.set(1.7, 0.004, 0);
  pool.renderOrder = -1;
  scene.add(pool);

  const steel = new MeshStandardMaterial({ color: 0xb9c4c0, roughness: 0.38, metalness: 0.85 });
  const dark = new MeshStandardMaterial({ color: 0x1c2523, roughness: 0.5, metalness: 0.5 });
  const rackPaint = new MeshStandardMaterial({ color: 0x24423b, roughness: 0.48, metalness: 0.4 });
  const pine = new MeshStandardMaterial({ map: wood("#b88f60", "#5f4024"), roughness: 0.88 });

  scene.add(buildPallet(pine));
  const scanner = buildScanner(steel, dark);
  scene.add(scanner.group);
  const stamp = buildStamp(steel);
  scene.add(stamp);

  const rack = buildRack(rackPaint, pine);
  rack.position.set(-8, 0, -1.4);
  rack.rotation.y = 0.12;
  scene.add(rack);
  const old = new MeshStandardMaterial({ color: 0x9fb0aa, roughness: 0.6 });
  [["v1", -0.76], ["v2", 0]].forEach(([label, x]) => {
    const earlier = buildBlock({ shell: old, line: "#4d615a", label });
    earlier.position.set(x, 1.04 + BLOCK / 2, 0);
    earlier.rotation.y = x ? -0.09 : 0.06;
    rack.add(earlier);
  });

  const yardBox = buildContainer(dark);
  yardBox.group.position.set(2.5, 0, -1.35);
  yardBox.group.rotation.y = -Math.PI + 0.62;
  scene.add(yardBox.group);

  const block = buildBlock({
    shell: new MeshPhysicalMaterial({
      color: 0xdfe6e2, roughness: 0.42, clearcoat: 0.55, clearcoatRoughness: 0.22,
      // Faint casting marks, so the block isn't a perfect computer white.
      bumpScale: 0.35,
      bumpMap: texture(512, 512, (ctx, w, h) => {
        ctx.fillStyle = "#808080";
        ctx.fillRect(0, 0, w, h);
        for (let i = 0; i < 9000; i++) {
          ctx.fillStyle = random() > 0.5 ? "rgba(255,255,255,.10)" : "rgba(0,0,0,.12)";
          ctx.fillRect(random() * w, random() * h, 1 + random() * 2, 1 + random() * 2);
        }
      }, { colour: false }),
    }),
    line: "#17806a", label: "v3",
  });
  const ink = new MeshStandardMaterial({
    transparent: true, opacity: 0, roughness: 0.7,
    map: texture(512, 512, (ctx, w, h) => {
      ctx.strokeStyle = "#14705c";
      ctx.lineCap = ctx.lineJoin = "round";
      ctx.lineWidth = 20;
      ctx.beginPath();
      ctx.roundRect(46, 46, w - 92, h - 92, 40);
      ctx.stroke();
      ctx.lineWidth = 52;
      ctx.beginPath();
      ctx.moveTo(140, 270);
      ctx.lineTo(226, 352);
      ctx.lineTo(378, 168);
      ctx.stroke();
      // Rubber never prints evenly.
      ctx.globalCompositeOperation = "destination-out";
      for (let i = 0; i < 900; i++) {
        ctx.globalAlpha = random() * 0.8;
        ctx.fillRect(random() * w, random() * h, random() * 5, random() * 4);
      }
    }),
  });
  const mark = new Mesh(new PlaneGeometry(0.42, 0.42), ink);
  mark.rotation.set(-Math.PI / 2, 0, 0.09);
  mark.position.y = BLOCK / 2 + 0.002;
  mark.receiveShadow = true;
  block.add(mark);
  scene.add(block);

  scene.updateMatrixWorld(true);
  const onPallet = new Vector3(0, 0.19 + BLOCK / 2, 0);
  const onRack = rack.localToWorld(new Vector3(0.76, 1.04 + BLOCK / 2, 0));
  const atDoor = yardBox.group.localToWorld(new Vector3(L / 2 + 0.75, 0.2 + BLOCK / 2, 0));
  const inside = yardBox.group.localToWorld(new Vector3(L / 2 - 0.62, 0.17 + BLOCK / 2, 0));
  const doorTurn = yardBox.group.rotation.y + Math.PI / 2;

  const from = new Vector3(), at = new Vector3(), pointer = new Vector2(), eased = new Vector2();
  let size = [0, 0], night = 0, phone = false;

  function hop(a, b, k, height) {
    block.position.lerpVectors(a, b, k);
    block.position.y += Math.sin(k * Math.PI) * height;
  }

  function pose(t) {
    const leg = Math.min(Math.floor(t), SHOTS.length - 2);
    const k = smoothstep(t - leg, 0.12, 0.88);
    from.lerpVectors(SHOTS[leg][0], SHOTS[leg + 1][0], k);
    at.lerpVectors(SHOTS[leg][1], SHOTS[leg + 1][1], k);
    if (phone) from.sub(at).multiplyScalar(lerp(SHOTS[leg][2], SHOTS[leg + 1][2], k)).add(at);

    // 1. The scanner rolls over the model and stops on the far side. It's gone by the time the
    // reader is back from the rack, since it would be standing in front of the container.
    scanner.group.position.x = lerp(-0.95, 1.02, during(t, 0.5, 1.5));
    scanner.group.visible = t < 2.9;
    const lit = during(t, 0.35, 0.6) * (1 - during(t, 1.4, 1.6));
    scanner.glow.emissiveIntensity = lit * 4;
    scanner.curtain.opacity = lit * 0.34;
    scanner.lamp.intensity = lit * 3.2;

    // 2. The stamp falls quickly, rests, and lifts slowly.
    const down = during(t, 1.6, 1.86) ** 2;
    const up = during(t, 1.96, 2.4);
    const top = 0.19 + BLOCK;
    stamp.position.set(up * 0.35, top + (1 - down) * 2.6 + up * 0.62 + during(t, 2.4, 2.7) * 2.4, -up * 0.1);
    stamp.rotation.set(0, 0.09, -up * 0.32);
    stamp.visible = t > 1.45 && t < 2.8;
    ink.opacity = t > 1.86 ? 0.96 : 0;

    // 3 and 4. Onto the rack beside earlier versions, then to the container.
    const shelve = during(t, 2.2, 2.86);
    const leave = during(t, 3.14, 3.72);
    const load = during(t, 3.72, 3.94);
    if (load > 0) hop(atDoor, inside, load, 0);
    else if (leave > 0) hop(onRack, atDoor, leave, 0.75);
    else hop(onPallet, onRack, shelve, 0.55);
    const press = t > 1.8 && t < 2 ? Math.sin(((t - 1.8) / 0.2) * Math.PI) * 0.012 : 0;
    block.position.y -= press;
    block.rotation.y = lerp(lerp(0.32, rack.rotation.y, shelve), doorTurn, leave);

    const open = 1 - during(t, 4.12, 4.46);
    yardBox.doors.forEach(({ hinge, side }, i) => (hinge.rotation.y = side * open * (i ? 1.95 : 2.1)));
  }

  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h || (w === size[0] && h === size[1])) return;
    size = [w, h];
    phone = w < 832;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, phone ? 1.75 : 2));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.fov = phone ? 46 : 32;
    camera.updateProjectionMatrix();
  }

  return {
    setPointer: (x, y) => pointer.set(x, y),
    // `night` is a target; `dt` of Infinity jumps straight there.
    render(t, dark01, dt, time) {
      resize();
      t = clamp(t, 0, 5);
      const ease = 1 - Math.exp(-dt * 4);
      night = lerp(night, dark01, dt === Infinity ? 1 : ease);
      eased.lerp(pointer, dt === Infinity ? 1 : ease);
      pose(t);
      // Text sits on the left of a wide screen, so the picture moves right. On a phone the text
      // is above it for the hero and below it after that.
      const [w, h] = size;
      if (phone) camera.setViewOffset(w, h, 0, h * lerp(-0.3, 0.2, during(t, 0.1, 0.8)), w, h);
      else camera.setViewOffset(w, h, -w * 0.21, 0, w, h);
      camera.position.copy(from);
      camera.position.x += eased.x * 0.22;
      camera.position.y -= eased.y * 0.12;
      camera.lookAt(at);

      sun.intensity = lerp(2.5, 0.22, night);
      sun.color.set(0xfff3df).lerp(new Color(0x9cc7ff), night);
      scene.environmentIntensity = lerp(0.5, 0.07, night);
      flood.intensity = night * 60;
      pool.material.opacity = night * 0.62;
      const beat = 0.5 + 0.5 * Math.sin(time * 2.4);
      yardBox.lens.emissiveIntensity = night * (0.5 + beat * 1.5);
      yardBox.beacon.intensity = night * (0.6 + beat * 2.6);
      renderer.render(scene, camera);
    },
    dispose: () => renderer.dispose(),
  };
}
