// Things that appear in more than one scene: the model block and the shipping container.
import {
  BackSide, BufferAttribute, BufferGeometry, Color, CylinderGeometry, DoubleSide, Group, Mesh, MeshStandardMaterial,
  PlaneGeometry, PointLight, SphereGeometry,
} from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { random } from "./noise.js";
import { box, drawn, fuse, mesh, metres, scanned, weather } from "./stage.js";

export const BLOCK = 0.62;

/** The model: a cast metal block with a decision tree let into its faces, since tabular models are
 *  what Verity takes today. */
export async function buildBlock(label, { glow = 0.6, rust = 0.12, tint = 0xc4cfd0 } = {}) {
  const group = new Group();
  const shell = weather(await scanned("metal_plate_02", { size: 0.8, color: tint, envMapIntensity: 1.8, metalness: 0.7 }), { grime: 0.7, rust, scale: 2.2 });
  group.add(mesh(metres(new RoundedBoxGeometry(BLOCK, BLOCK, BLOCK, 4, 0.03)), shell));
  const plate = (paint) => drawn(512, 512, (ctx) => {
    // A dark cut first, then the enamel that fills it.
    for (const [colour, extra] of [["#05090a", 12], [paint, 0]]) {
      ctx.strokeStyle = ctx.fillStyle = colour;
      ctx.lineWidth = 11 + extra;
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
        ctx.arc(x, y, (i ? 24 : 31) + extra / 2, 0, Math.PI * 2);
        ctx.fill();
      });
      ctx.font = "500 46px 'IBM Plex Mono', monospace";
      ctx.textAlign = "right";
      ctx.lineWidth = extra;
      if (extra) ctx.strokeText(label, 462, 466);
      ctx.fillText(label, 462, 466);
    }
  });
  const inlay = new MeshStandardMaterial({
    map: plate("#6fd8bd"), emissiveMap: plate("#4fe0b8"), emissive: 0xffffff, emissiveIntensity: glow, color: glow < 0.2 ? 0x5a625f : 0xffffff,
    transparent: true, roughness: 0.28, metalness: 0.1, polygonOffset: true, polygonOffsetFactor: -2,
  });
  const face = new PlaneGeometry(BLOCK * 0.86, BLOCK * 0.86);
  for (let i = 0; i < 4; i++) {
    const side = new Mesh(face, inlay);
    side.rotation.y = (i * Math.PI) / 2;
    side.position.set(Math.sin(side.rotation.y), 0, Math.cos(side.rotation.y)).multiplyScalar(BLOCK / 2 + 0.0015);
    side.receiveShadow = true;
    group.add(side);
  }
  // Lifting lugs, so the hoist has something to hold.
  for (const x of [-0.2, 0.2]) group.add(mesh(new CylinderGeometry(0.022, 0.028, 0.03, 16), shell, x, BLOCK / 2 + 0.012, 0.2));
  return Object.assign(group, { shell, inlay, wear: shell.userData.wear });
}

export function buildPallet(timber) {
  const group = new Group();
  for (let i = 0; i < 6; i++) {
    const plank = box(1.15, 0.03, 0.135 + random() * 0.015, timber, (random() - 0.5) * 0.02, 0.172 + random() * 0.004, -0.45 + i * 0.18);
    plank.rotation.y = (random() - 0.5) * 0.02;
    group.add(plank);
  }
  for (const x of [-0.5, 0, 0.5]) group.add(box(0.11, 0.1, 1.05, timber, x, 0.105, 0, true), box(0.13, 0.03, 1.05, timber, x, 0.025, 0, true));
  return fuse(group);
}

// A folded steel sheet with real folds, so light and shadow break across it as on the real thing.
function corrugated(length, height, folds, depth) {
  const profile = [], pitch = length / folds;
  for (let i = 0; i < folds; i++) {
    const x = i * pitch;
    profile.push([x, 0], [x + pitch * 0.32, 0], [x + pitch * 0.5, -depth], [x + pitch * 0.82, -depth]);
  }
  profile.push([length, 0]);
  const position = [], sheet = [];
  for (let i = 0; i < profile.length - 1; i++) {
    const [x0, z0] = profile[i], [x1, z1] = profile[i + 1];
    for (const [x, y, z] of [[x0, 0, z0], [x1, 0, z1], [x1, height, z1], [x0, 0, z0], [x1, height, z1], [x0, height, z0]]) {
      position.push(x - length / 2, y, z);
      sheet.push(x / length, y / height);
    }
  }
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new BufferAttribute(new Float32Array(position), 3));
  geometry.computeVertexNormals();
  metres(geometry);
  geometry.setAttribute("sheet", new BufferAttribute(new Float32Array(sheet), 2));
  return geometry;
}

export const L = 3.7, H = 1.62, W = 1.56;

// The scan is a plain green, so the tint pushes it to the logo's teal. Blue goes past 1 on purpose.
const BRAND = new Color().setRGB(0.16, 0.62, 1.15);

/** The steel is one scan, tinted per container. Doors are at the +x end. */
export async function buildContainer({ paint = BRAND, letters = "VERITY", rust = 0.3, doors: opening = true } = {}) {
  const group = new Group();
  const skin = async (options = {}, wear = {}) =>
    weather(await scanned("green_metal_rust", { size: 1.3, color: paint, metalness: 0.55, ...options }), { grime: 0.75, streaks: 0.8, rust, scale: 1.1, damp: 0.5, ...wear });
  const lettering = letters && drawn(2048, 896, (ctx, w, h) => {
    ctx.fillStyle = "#fff";
    ctx.font = "700 440px 'IBM Plex Sans Condensed', 'Arial Narrow', sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(letters, w / 2, h * 0.5, w * 0.82);
  });
  const [plain, side, frame, lining, floor, steel] = await Promise.all([
    skin({ side: DoubleSide }), skin({}, { lettering }), skin({ side: DoubleSide }, { rust: rust + 0.08 }),
    skin({ side: BackSide }, { rust: rust + 0.05 }), scanned("wooden_rough_planks", { size: 1.4, color: 0x9a8a78 }),
    scanned("metal_plate_02", { size: 0.5, color: 0xa8adaa }).then((m) => weather(m, { rust: 0.34, scale: 3 })),
  ]);
  const wall = corrugated(L - 0.12, H - 0.2, 21, 0.026);
  for (const sign of [1, -1]) {
    const outer = mesh(wall, side, 0, 0.14, sign * (W / 2 - 0.012));
    if (sign < 0) outer.rotation.y = Math.PI;
    const inner = new Mesh(wall, lining);
    inner.position.copy(outer.position);
    inner.rotation.copy(outer.rotation);
    inner.receiveShadow = true;
    group.add(outer, inner);
  }
  const back = mesh(corrugated(W - 0.1, H - 0.2, 7, 0.045), plain, -L / 2 + 0.03, 0.14, 0);
  back.rotation.y = -Math.PI / 2;
  const roof = mesh(corrugated(L - 0.1, W - 0.08, 17, 0.025), plain, 0, H - 0.02, W / 2 - 0.04);
  roof.rotation.x = -Math.PI / 2;
  group.add(back, roof);
  for (const z of [-W / 2, W / 2]) {
    group.add(box(L, 0.1, 0.075, frame, 0, H - 0.04, z), box(L, 0.13, 0.075, frame, 0, 0.09, z));
    for (const x of [-L / 2, L / 2]) {
      group.add(box(0.1, H, 0.1, frame, x, H / 2, z));
      for (const y of [0.055, H - 0.02]) group.add(box(0.145, 0.115, 0.13, frame, x, y, z));
    }
  }
  for (const x of [-L / 2, L / 2]) group.add(box(0.09, 0.1, W, frame, x, H - 0.04, 0), box(0.09, 0.12, W, frame, x, 0.09, 0));
  group.add(box(L - 0.1, 0.03, W - 0.08, floor, 0, 0.15, 0));

  const doors = [-1, 1].map((sign) => {
    const hinge = new Group();
    hinge.position.set(L / 2 + 0.03, 0.16, sign * (W / 2 - 0.055));
    const dw = W / 2 - 0.06, dh = H - 0.27;
    const panel = mesh(corrugated(dw - 0.08, dh - 0.08, 4, 0.03), plain, 0.026, 0.04, (-sign * dw) / 2);
    panel.rotation.y = Math.PI / 2;
    hinge.add(panel);
    hinge.add(box(0.045, 0.06, dw, frame, 0, 0.03, (-sign * dw) / 2), box(0.045, 0.06, dw, frame, 0, dh - 0.03, (-sign * dw) / 2));
    hinge.add(box(0.045, dh, 0.05, frame, 0, dh / 2, -sign * 0.025), box(0.045, dh, 0.05, frame, 0, dh / 2, -sign * (dw - 0.025)));
    for (const place of [0.32, 0.76]) {
      const z = -sign * dw * place;
      hinge.add(mesh(new CylinderGeometry(0.013, 0.013, dh + 0.05, 12), steel, 0.066, dh / 2, z));
      for (const y of [0.09, 0.5, dh - 0.09]) hinge.add(box(0.045, 0.05, 0.075, steel, 0.05, y, z));
      hinge.add(box(0.016, 0.028, 0.22, steel, 0.092, 0.55, z + sign * 0.09));
    }
    group.add(fuse(hinge));
    return { hinge, side: sign };
  });
  if (!opening) {
    // These never open, so the doors join the rest.
    for (const { hinge } of doors) {
      hinge.updateMatrix();
      for (const m of [...hinge.children]) {
        m.applyMatrix4(hinge.matrix);
        group.add(m);
      }
      group.remove(hinge);
    }
    return { group: fuse(group), doors };
  }

  const lens = new MeshStandardMaterial({ color: 0x0e3a30, emissive: 0x35f0b8, emissiveIntensity: 0, roughness: 0.15 });
  group.add(mesh(new CylinderGeometry(0.07, 0.085, 0.05, 24), steel, L / 2 - 0.12, H + 0.035, W / 2 - 0.14));
  const dome = mesh(new SphereGeometry(0.055, 24, 16, 0, Math.PI * 2, 0, Math.PI / 2), lens, L / 2 - 0.12, H + 0.06, W / 2 - 0.14);
  dome.scale.y = 1.35;
  dome.castShadow = false;
  const beacon = new PointLight(0x35f0b8, 0, 7, 1.7);
  beacon.position.set(L / 2 + 0.05, H + 0.32, W / 2 - 0.05);
  // A work light bolted inside, which shows when the doors are open.
  const tube = new MeshStandardMaterial({ color: 0x222222, emissive: 0xffd6a0, emissiveIntensity: 5 });
  group.add(box(1.1, 0.03, 0.05, tube, 0.6, H - 0.13, 0));
  const inside = new PointLight(0xffc98a, 2.4, 2.6, 1.6);
  inside.position.set(0.9, H - 0.4, 0);
  group.add(dome, beacon, inside);
  fuse(group);
  return { group, doors, lens, beacon, inside, tube };
}
