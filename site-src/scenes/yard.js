// Home: a freight yard after rain. The model is scanned, pressed, craned onto the rack beside its
// earlier versions, then craned to the container, which closes and keeps watch.
import { perform } from "../perform.js";
import {
  CylinderGeometry, DirectionalLight, DoubleSide, Group, MathUtils, Mesh, MeshBasicMaterial, MeshStandardMaterial,
  PlaneGeometry, ShaderMaterial, AdditiveBlending, Color, TorusGeometry, Vector3,
} from "three";
import { BLOCK, buildBlock, buildContainer, buildPallet, H, L } from "../parts.js";
import { drift, NOISE, noiseMap } from "../noise.js";
import { box, createStage, fuse, lamp, mesh, metres, object, scanned, specks, weather } from "../stage.js";

const { lerp, smoothstep: during } = MathUtils;

perform((view) => createStage(view, {
  lighting: [0x8fb0c4, 0x2a2622], ambience: 4.2, sky: 0x0b1215, haze: 0.052, exposure: 1.25, bloom: 0.32,
  ground: { scan: "concrete_floor_worn_001", size: 3.2, puddles: 0.56, tint: 0x8d9391 },
  shots: [
    [[-2.7, 1.7, 7.1], [1.15, 0.78, -0.5], 1.45],
    [[-2.0, 1.45, 3.7], [0, 0.72, 0], 1.12],
    [[-1.35, 1.65, 3.4], [0, 0.85, 0], 1.12],
    [[-7.2, 1.55, 3.9], [-8.1, 0.95, -1.4], 1.2],
    [[-0.75, 1.5, 5.8], [2.05, 0.82, -0.7], 1.3],
    [[-1.7, 0.95, 6.2], [2.05, 0.98, -0.9], 1.35],
  ],
  async build({ scene }) {
    const [steel, frame, timber, deck] = await Promise.all([
      scanned("metal_plate_02", { size: 0.6, color: 0x8b9292 }).then((m) => weather(m, { rust: 0.3, scale: 2.5 })),
      scanned("green_metal_rust", { size: 0.9, color: 0x39464a, metalness: 0.6 }).then((m) => weather(m, { rust: 0.36, grime: 0.8, scale: 2 })),
      scanned("wooden_rough_planks", { size: 1.2, color: 0xb9a68e }).then((m) => weather(m, { grime: 0.7, damp: 0.35, scale: 1.6 })),
      scanned("wooden_rough_planks", { size: 1.6, color: 0x8f8271 }).then((m) => weather(m, { grime: 0.8, scale: 1.4 })),
    ]);
    const [block, v1, v2, yardBox, rusty, navy, barrier, truck, barrel, crate] = await Promise.all([
      buildBlock("v3"), buildBlock("v1", { glow: 0.05, rust: 0.4, tint: 0x9aa09e }), buildBlock("v2", { glow: 0.08, rust: 0.3, tint: 0xa8afae }),
      buildContainer(), buildContainer({ paint: 0xb8755c, letters: null, rust: 0.42, doors: false }),
      buildContainer({ paint: 0x6d8fb4, letters: null, rust: 0.34, doors: false }),
      object("concrete_road_barrier", 0.62), object("hand_truck", 1.15), object("Barrel_01", 0.72), object("wooden_crate_02", 0.5),
    ]);

    /* The yard around it */
    scene.add(buildPallet(timber));
    yardBox.group.position.set(2.5, 0, -1.35);
    yardBox.group.rotation.y = -Math.PI + 0.62;
    scene.add(yardBox.group);
    const stack = (source, x, y, z, turn) => {
      const copy = source.group.clone();
      copy.position.set(x, y, z);
      copy.rotation.y = turn;
      scene.add(copy);
    };
    stack(rusty, 5.6, 0, -6.2, 0.5);
    stack(navy, 5.3, H + 0.02, -6.3, 0.46);
    stack(navy, 0.4, 0, -8.2, 0.12);
    stack(rusty, 0.5, H + 0.02, -8.3, 0.1);
    stack(rusty, -4.6, 0, -7.6, -0.18);
    stack(navy, -9.6, 0, -6.6, 0.1);
    stack(rusty, -9.3, H + 0.02, -6.7, 0.14);
    const place = (thing, x, z, turn, y = 0) => {
      thing.position.set(x, y, z);
      thing.rotation.y = turn;
      scene.add(thing);
      return thing;
    };
    place(barrier, -2.7, -3.1, 0.25);
    place(barrier.clone(), -4.2, -3.0, -0.1);
    place(truck, 0.55, -2.6, 2.6);
    place(barrel, 4.9, 0.3, 0.4);
    place(barrel.clone(), 5.5, -0.2, 2.1);
    place(crate.clone(), -6.0, -2.3, -0.4);

    /* Scanner gate */
    const gate = new Group();
    for (const z of [-0.72, 0.72]) gate.add(box(0.12, 1.42, 0.12, frame, 0, 0.71, z), box(0.36, 0.05, 0.24, steel, 0, 0.025, z));
    gate.add(box(0.15, 0.15, 1.6, frame, 0, 1.46, 0));
    const strip = new MeshStandardMaterial({ color: 0x06110e, emissive: 0x3df0c4, emissiveIntensity: 0, roughness: 0.2 });
    gate.add(box(0.03, 0.02, 1.24, strip, 0, 1.377, 0));
    for (const z of [-0.655, 0.655]) gate.add(box(0.03, 1.1, 0.012, strip, 0, 0.78, z));
    const beam = new ShaderMaterial({
      transparent: true, depthWrite: false, side: DoubleSide, blending: AdditiveBlending,
      uniforms: { uNoise: noiseMap, uOn: { value: 0 }, uTime: { value: 0 }, uColour: { value: new Color(0x2fe8b8) } },
      vertexShader: "varying vec3 vAt; varying vec2 vUv; void main() { vUv = uv; vec4 w = modelMatrix * vec4(position, 1.); vAt = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }",
      fragmentShader: `varying vec3 vAt; varying vec2 vUv; uniform float uOn, uTime; uniform vec3 uColour; ${NOISE}
        void main() {
          float mist = fbm(vAt * vec3(2., 3., 5.) + vec3(0., -uTime * .5, uTime * .2));
          float line = smoothstep(.75, 1., sin(vUv.y * 150. - uTime * 5.) * .5 + .5) * .22;
          gl_FragColor = vec4(uColour * uOn * (mist * mist * .75 + line) * smoothstep(0., .25, vUv.y), 1.);
        }`,
    });
    const sheet = new Mesh(new PlaneGeometry(1.3, 1.17), beam);
    sheet.rotation.y = Math.PI / 2;
    sheet.position.y = 0.79;
    fuse(gate);
    gate.add(sheet);
    scene.add(gate);

    /* Press */
    const press = new Group();
    const shaft = mesh(metres(new CylinderGeometry(0.085, 0.085, 5, 32)), steel, 0, 2.85, 0);
    press.add(box(0.5, 0.09, 0.5, steel, 0, 0.045, 0), box(0.3, 0.12, 0.3, frame, 0, 0.15, 0), shaft);
    press.add(mesh(metres(new CylinderGeometry(0.16, 0.16, 0.12, 32)), frame, 0, 0.27, 0));
    for (const x of [-0.17, 0.17]) for (const z of [-0.17, 0.17]) press.add(mesh(new CylinderGeometry(0.028, 0.028, 0.04, 6), steel, x, 0.105, z));
    scene.add(fuse(press));
    const mark = new MeshStandardMaterial({ color: 0x0b2a22, emissive: 0x4fe0b8, emissiveIntensity: 0, roughness: 0.4, transparent: true });
    const tick = new Group();
    tick.add(box(0.15, 0.006, 0.05, mark, -0.075, 0, 0.045), box(0.3, 0.006, 0.05, mark, 0.075, 0, 0));
    tick.children[0].rotation.y = -0.8;
    tick.children[1].rotation.y = 0.85;
    tick.position.y = BLOCK / 2 + 0.003;
    block.add(tick);

    /* Rack */
    const rack = new Group();
    for (const x of [-1.2, 1.2]) for (const z of [-0.36, 0.36]) rack.add(box(0.065, 1.75, 0.065, frame, x, 0.875, z), box(0.13, 0.015, 0.13, steel, x, 0.008, z));
    for (const y of [0.22, 1.02]) {
      rack.add(box(2.42, 0.035, 0.74, deck, 0, y, 0));
      for (const z of [-0.37, 0.37]) rack.add(box(2.42, 0.085, 0.035, frame, 0, y - 0.045, z));
    }
    fuse(rack);
    rack.position.set(-8, 0, -1.4);
    rack.rotation.y = 0.12;
    v1.position.set(-0.76, 1.04 + BLOCK / 2, 0);
    v2.position.set(0, 1.04 + BLOCK / 2, 0.02);
    v1.rotation.y = 0.07;
    v2.rotation.y = -0.09;
    const low = crate.clone();
    low.position.set(-0.6, 0.24, 0);
    low.rotation.y = 0.2;
    rack.add(v1, v2, low);
    scene.add(rack);

    /* Hoist: a lifting plate on a cable that hangs from out of sight */
    const hoist = new Group(), swing = new Group();
    swing.position.y = 7;
    hoist.add(swing);
    const plate = new Group();
    plate.position.y = -7;
    swing.add(plate);
    plate.add(mesh(metres(new CylinderGeometry(0.21, 0.23, 0.07, 40)), frame, 0, 0.045, 0), mesh(metres(new CylinderGeometry(0.1, 0.14, 0.07, 24)), steel, 0, 0.115, 0));
    const ring = mesh(new TorusGeometry(0.05, 0.013, 12, 24), steel, 0, 0.19, 0);
    plate.add(ring, mesh(new CylinderGeometry(0.012, 0.012, 9, 8), steel, 0, 4.73, 0));
    scene.add(hoist, block);

    /* Light */
    const moon = new DirectionalLight(0x86a9c8, 0.55);
    moon.position.set(6, 7, -5);
    scene.add(moon);
    const main = lamp(scene, { at: [-1.6, 4.9, 2.2], to: [0.5, 0.3, -0.35], colour: 0xffdcb4, power: 175, angle: 0.62, haze: 0.32, shadow: 1024, reach: 12 });
    const shelf = lamp(scene, { at: [-6.6, 4.4, 1.4], to: [-8.1, 0.8, -1.4], colour: 0xffdcb4, power: 130, angle: 0.55, haze: 0.4, reach: 10 });
    const rim = lamp(scene, { at: [3.6, 4.4, -5.0], to: [1.0, 0.6, -0.6], colour: 0x9fd0e6, power: 90, angle: 0.75, haze: 0.42, shadow: 0, reach: 12, length: 5.2 });
    specks(scene, { count: 420, centre: [0.4, 1.6, 0.6], spread: [3.6, 1.7, 2.6], strength: 0.42 });
    specks(scene, { count: 200, centre: [-8, 1.6, -0.4], spread: [2.4, 1.6, 1.8], strength: 0.4 });

    scene.updateMatrixWorld(true);
    const teal = yardBox.beacon, beaconAt = teal.getWorldPosition(new Vector3());
    scene.add(teal);
    const onPallet = new Vector3(0, 0.19 + BLOCK / 2, 0);
    const onRack = rack.localToWorld(new Vector3(0.76, 1.04 + BLOCK / 2, 0));
    const atDoor = yardBox.group.localToWorld(new Vector3(L / 2 + 0.75, 0.2 + BLOCK / 2, 0));
    const inside = yardBox.group.localToWorld(new Vector3(L / 2 - 0.62, 0.17 + BLOCK / 2, 0));
    const doorTurn = yardBox.group.rotation.y + Math.PI / 2;
    // As a crane does it: up, across, down.
    const carry = (a, b, k, height) => {
      block.position.lerpVectors(a, b, during(k, 0.14, 0.86));
      block.position.y = lerp(a.y, b.y, during(k, 0.55, 1)) + height * during(k, 0, 0.3) * (1 - during(k, 0.7, 1));
    };

    return (t, time) => {
      gate.position.x = lerp(-0.98, 1.05, during(t, 0.5, 1.5));
      gate.visible = t < 2.9;
      const lit = during(t, 0.3, 0.6) * (1 - during(t, 1.4, 1.6)) * (0.9 + 0.1 * drift(time * 14, 1));
      strip.emissiveIntensity = lit * 5;
      beam.uniforms.uOn.value = lit;
      beam.uniforms.uTime.value = time;
      sheet.visible = lit > 0.01;

      const down = during(t, 1.6, 1.86) ** 2, up = during(t, 1.96, 2.2);
      press.position.y = 0.19 + BLOCK + (1 - down) * 2.6 + up * 3.2;
      press.visible = t > 1.4 && t < 2.3;
      mark.opacity = t > 1.86 ? 1 : 0;
      mark.emissiveIntensity = t > 1.86 ? 0.5 + 5 * (1 - during(t, 1.96, 2.7)) : 0;

      const shelve = during(t, 2.32, 2.9), leave = during(t, 3.14, 3.66), load = during(t, 3.74, 3.96);
      if (load > 0) block.position.lerpVectors(atDoor, inside, load);
      else if (leave > 0) carry(onRack, atDoor, leave, 0.85);
      else carry(onPallet, onRack, shelve, 0.95);
      if (t > 1.82 && t < 1.98) block.position.y -= Math.sin(((t - 1.82) / 0.16) * Math.PI) * 0.01;
      block.rotation.y = lerp(lerp(0.32, rack.rotation.y, shelve), doorTurn, leave);

      // The cable hangs straight when it's loaded and still, and trails when it moves.
      const moving = Math.sin(shelve * Math.PI) + Math.sin(leave * Math.PI);
      const off = Math.max(1 - during(t, 2.18, 2.32), during(t, 2.9, 2.98) * (1 - during(t, 3.05, 3.14)) * 0.35, during(t, 3.68, 3.8));
      hoist.position.copy(block.position);
      if (load > 0) hoist.position.copy(atDoor);
      hoist.position.y += BLOCK / 2 + off * 4;
      hoist.visible = t > 2.15 && t < 3.85;
      swing.rotation.z = (shelve < 1 ? -1 : 1) * moving * 0.012 + drift(time * 0.7, 3) * 0.004;
      block.rotation.z = off < 0.01 ? swing.rotation.z * 4 : 0;
      block.rotation.x = off < 0.01 && moving > 0 ? drift(time * 0.8, 4) * 0.02 * moving : 0;

      const open = 1 - during(t, 4.12, 4.46);
      yardBox.doors.forEach(({ hinge, side }, i) => (hinge.rotation.y = side * open * (i ? 1.95 : 2.1)));
      const shut = 1 - open;
      yardBox.inside.intensity = 2.4 * open;
      yardBox.tube.emissiveIntensity = 5 * open;

      // Then the yard goes quiet and only the container is awake.
      const late = during(t, 4.4, 4.9);
      main.set((1 - late * 0.82) * (0.97 + 0.03 * drift(time * 5, 6)));
      shelf.set(during(t, 1.9, 2.5) * (1 - during(t, 3.7, 4.1)));
      rim.set(1 - late * 0.45);
      moon.intensity = 0.55 + late * 0.35;
      const pulse = Math.max(0, Math.sin(time * 2.2)) ** 3;
      yardBox.lens.emissiveIntensity = shut * (0.8 + pulse * 7);
      // One green light does two jobs: the scanner's, then the beacon's.
      if (t < 2) teal.position.set(gate.position.x, 1.1, 0);
      else teal.position.copy(beaconAt);
      teal.intensity = t < 2 ? lit * 4 : shut * (0.8 + pulse * 11);
    };
  },
}));
