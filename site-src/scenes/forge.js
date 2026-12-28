// Training: the live model corrodes as the world moves on, an alarm lamp turns, and a new one is
// cast red-hot, cools and takes its place. The rust and the heat are both noise in the shader.
import { perform } from "../perform.js";
import { CylinderGeometry, DirectionalLight, MathUtils, MeshStandardMaterial, PointLight } from "three";
import { BLOCK, buildBlock } from "../parts.js";
import { drift } from "../noise.js";
import { box, createStage, lamp, mesh, metres, object, scanned, specks, weather } from "../stage.js";

const { lerp, smoothstep: during } = MathUtils;

perform((view) => createStage(view, {
  lighting: "abandoned_workshop_02", ambience: 0.3, sky: 0x0e0d0c, haze: 0.07, exposure: 1.25, bloom: 0.42,
  ground: { scan: "concrete_floor_worn_001", size: 2.8, puddles: 0.4, tint: 0x7d7a76 },
  shots: [
    [[-1.9, 1.75, 5.2], [0.35, 0.95, -0.1], 1.4],
    [[-1.35, 1.5, 3.2], [0, 1.03, 0], 1.15],
    [[0.75, 1.42, 2.6], [0, 1.06, 0], 1.25],
    [[-1.0, 1.25, 3.0], [0.15, 1.1, -0.1], 1.2],
    [[-0.5, 1.65, 4.2], [0.5, 0.98, 0], 1.25],
    [[-1.5, 1.45, 4.3], [0.72, 1.0, 0], 1.3],
  ],
  async build({ scene }) {
    const [iron, frame, wood, wall] = await Promise.all([
      scanned("rusty_metal_02", { size: 1, color: 0x9a9088 }).then((m) => weather(m, { grime: 0.8, scale: 1.6 })),
      scanned("green_metal_rust", { size: 0.9, color: 0x3a4042, metalness: 0.6 }).then((m) => weather(m, { rust: 0.4, scale: 2 })),
      scanned("wooden_rough_planks", { size: 1.4, color: 0x9c8874 }).then((m) => weather(m, { grime: 0.8, scale: 1.3 })),
      scanned("concrete_floor_worn_001", { size: 2.6, color: 0x807c76, metalness: 0 }).then((m) => weather(m, { grime: 0.9, streaks: 0.8, scale: 0.6 })),
    ]);
    const [old, fresh, shade, toolbox, barrel, crate, siren] = await Promise.all([
      buildBlock("v3"), buildBlock("v4", { rust: 0.05 }), object("hanging_industrial_lamp", 0.95), object("metal_toolbox", 0.3),
      object("Barrel_01", 0.88), object("wooden_crate_02", 0.55), object("security_light", 0.34),
    ]);
    // A heavy table: steel plate on timber legs.
    scene.add(box(3.6, 0.07, 1.15, iron, 0.55, 0.665, 0));
    for (const x of [-1.1, 0.55, 2.2]) for (const z of [-0.45, 0.45]) scene.add(box(0.14, 0.63, 0.14, wood, x, 0.315, z, true));
    scene.add(box(3.4, 0.12, 0.05, frame, 0.55, 0.57, 0.52), box(3.4, 0.12, 0.05, frame, 0.55, 0.57, -0.52));
    const back = box(16, 6, 0.2, wall, 0, 3, -3.1);
    back.renderOrder = 1; // drawn after everything in front of it
    scene.add(back);
    // A low plinth under each block, and the pipework behind.
    for (const x of [0, 1.45]) scene.add(mesh(metres(new CylinderGeometry(0.46, 0.5, 0.05, 48)), frame, x, 0.725, 0));
    for (const [y, r] of [[2.35, 0.09], [2.62, 0.05]]) {
      const pipe = mesh(metres(new CylinderGeometry(r, r, 16, 24)), iron, 0, y, -2.86);
      pipe.rotation.z = Math.PI / 2;
      scene.add(pipe);
    }
    toolbox.position.set(2.12, 0.7, -0.3);
    toolbox.rotation.y = -0.55;
    barrel.position.set(3.3, 0, -1.7);
    crate.position.set(-2.4, 0, -1.6);
    crate.rotation.y = 0.4;
    siren.position.set(2.0, 2.0, -2.95);
    scene.add(toolbox, barrel, crate, siren, old, fresh);
    const top = 0.75 + BLOCK / 2;

    shade.position.set(0.05, 2.45, 0.1);
    scene.add(shade);
    const bulb = new MeshStandardMaterial({ color: 0x332211, emissive: 0xffc890, emissiveIntensity: 6 });
    const main = lamp(scene, { at: [0.05, 2.5, 0.1], to: [0.05, 0.7, 0], colour: 0xffbf86, power: 46, angle: 0.62, haze: 0.45, shadow: 2048, reach: 6, blur: 7 });
    const second = lamp(scene, { at: [2.3, 3.0, 1.7], to: [1.4, 0.8, 0], colour: 0xcfe0e6, power: 34, angle: 0.42, haze: 0.22, reach: 7 });
    const edge = new DirectionalLight(0x7fb0cc, 0.6);
    edge.position.set(3, 3, -4);
    scene.add(edge);
    const disc = mesh(new CylinderGeometry(0.075, 0.075, 0.01, 24), bulb, 0.05, 2.475, 0.1);
    disc.castShadow = false;
    scene.add(disc);

    const alarmLens = new MeshStandardMaterial({ color: 0x2a0604, emissive: 0xff2a12, emissiveIntensity: 0, roughness: 0.2 });
    const lens = mesh(new CylinderGeometry(0.07, 0.08, 0.14, 24), alarmLens, 1.2, 2.1, -2.9);
    const alarm = new PointLight(0xff3314, 0, 7, 1.5);
    alarm.position.set(1.2, 2.1, -2.45);
    const furnace = new PointLight(0xff6a1c, 0, 5, 1.6);
    furnace.position.set(1.45, 1.25, 0.65);
    scene.add(lens, alarm, furnace);
    specks(scene, { count: 300, centre: [0.4, 1.5, 0], spread: [2.4, 1.1, 1.3], size: 0.7, strength: 0.4 });
    const sparks = specks(scene, { count: 220, centre: [1.45, 1.5, 0], spread: [0.6, 0.9, 0.5], size: 0.75, colour: 0xff7a22, strength: 0 });

    return (t, time) => {
      // Rust creeps in from step 1, and by the alert it has eaten well into the block.
      const age = during(t, 1.1, 3.1);
      old.wear.uRust.value = lerp(0.12, 0.72, age);
      const failing = 0.5 + 0.5 * drift(time * 9, 2);
      old.inlay.emissiveIntensity = lerp(1.1, 0.03, age) * lerp(1, failing, during(t, 1.7, 2.6));
      old.inlay.color.setScalar(lerp(1, 0.22, age));
      old.position.set(0, top, 0);
      old.rotation.y = lerp(0.35, 0.05, during(t, 0.4, 2)) + age * 0.35;

      const red = during(t, 2.55, 2.85) * (1 - during(t, 3.45, 3.8));
      const turn = Math.max(0, Math.sin(time * 4.2)) ** 2;
      alarm.intensity = red * (3 + 26 * turn);
      alarmLens.emissiveIntensity = red * (1 + 9 * turn);

      // The new version drops in glowing, then cools from the outside in.
      const cast = during(t, 3.3, 3.75), cool = during(t, 3.8, 4.75);
      fresh.visible = cast > 0;
      fresh.position.set(1.45, top + (1 - cast) * 2.4, 0);
      fresh.rotation.y = -0.25 + 0.2 * during(t, 4, 5);
      const heat = lerp(1, 0, cool) * cast;
      fresh.wear.uHeat.value = heat;
      fresh.inlay.emissiveIntensity = during(cool, 0.75, 1) * 1.3;
      fresh.inlay.opacity = during(cool, 0.45, 0.8);
      furnace.intensity = heat * (4.5 + 1.4 * drift(time * 7, 5));
      sparks.uStrength.value = heat * 4;

      main.set(lerp(1, 0.42, red) * (1 - 0.45 * during(t, 3.3, 3.8)) * (0.97 + 0.03 * drift(time * 5, 8)));
      second.set(during(t, 4.3, 4.9));
    };
  },
}));
