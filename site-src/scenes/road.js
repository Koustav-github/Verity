// Roadmap: a wet road at night. The lamps are lit as far as the work has got, a barrier stands
// before the launch, and what comes later is still in the fog.
import { perform } from "../perform.js";
import { DirectionalLight, Group, MathUtils, MeshStandardMaterial, PointLight, SphereGeometry } from "three";
import { buildContainer } from "../parts.js";
import { drift, random } from "../noise.js";
import { box, createStage, fuse, lamp, mesh, object, scanned, specks, weather } from "../stage.js";

const { lerp, smoothstep: during } = MathUtils;
const LAMPS = [[-2.6, -1.5], [2.7, -6], [-2.6, -10.5], [2.7, -15], [-2.6, -19.5], [2.7, -24], [-2.6, -28.5]];
const AT = [-1.05, 0.66, 2.32]; // the barrier blocks, left to right
// The scroll position at which each lamp comes on.
const LIT = [-1, 0.45, 1.35, 1.75, 2.45, 3.3, 3.7];

perform((view) => createStage(view, {
  lighting: [0x8fb0c4, 0x2a2622], ambience: 4.2, sky: 0x0a1014, haze: 0.05, exposure: 1.3, bloom: 0.5,
  ground: { scan: "asphalt_02", size: 2.6, puddles: 0.52, tint: 0x7f8587 },
  shots: [
    [[-0.9, 1.35, 7.2], [0.5, 1.35, -5], 1.15],
    [[-0.5, 1.45, 2.6], [1.2, 1.15, -6.5], 1.2],
    [[-0.9, 1.3, -4.6], [0.35, 0.85, -11.5], 1.2],
    [[0.2, 1.5, -11.2], [0.4, 1.3, -22], 1.15],
    [[-0.3, 1.9, -17.5], [0.3, 1.9, -30], 1.1],
  ],
  async build({ scene }) {
    const [paint, kerb, container, post, barrier, crate, barrel] = await Promise.all([
      scanned("concrete_floor_worn_001", { size: 1.2, color: 0xcfcabb, metalness: 0 }),
      scanned("concrete_floor_worn_001", { size: 1.6, color: 0x8c8e8c, metalness: 0 }).then((m) => weather(m, { grime: 0.9, damp: 0.5, scale: 1 })),
      buildContainer({ rust: 0.32 }), object("street_lamp_01", 3.7), object("concrete_road_barrier", 0.78),
      object("wooden_crate_02", 0.55), object("Barrel_01", 0.86),
    ]);
    paint.transparent = true;
    paint.opacity = 0.55;
    const kerbs = new Group(), dashes = new Group();
    for (let z = 6; z > -44; z -= 2.6) {
      const dash = box(0.11, 0.004, 1.2, paint, 0, 0.003, z);
      dash.castShadow = false;
      dashes.add(dash);
    }
    for (const x of [-3.0, 3.1]) for (let i = 0; i < 26; i++) kerbs.add(box(0.26, 0.15 + random() * 0.01, 1.98, kerb, x + (random() - 0.5) * 0.02, 0.075, 6 - i * 2));

    scene.add(fuse(kerbs), dashes);

    container.group.position.set(4.6, 0, -8.6);
    container.group.rotation.y = -Math.PI / 2 + 0.42;
    container.doors.forEach(({ hinge }) => (hinge.rotation.y = 0));
    container.inside.intensity = 0;
    scene.add(container.group);
    crate.position.set(4.2, 0, -4.6);
    crate.rotation.y = 0.4;
    barrel.position.set(-4.0, 0, -7.4);
    scene.add(crate, barrel);

    // The barrier across the road, which swings aside once the reader is past "Before public launch".
    const blocks = AT.map((x, i) => {
      const b = i ? barrier.clone() : barrier;
      b.position.set(x, 0, -11.6 + Math.abs(i - 1) * 0.12);
      b.rotation.y = (i - 1) * 0.07;
      scene.add(b);
      return b;
    });
    const amber = blocks.map((b, i) => {
      const material = new MeshStandardMaterial({ color: 0x2a1602, emissive: 0xff9a1f, emissiveIntensity: 0, roughness: 0.2 });
      const light = new PointLight(0xff9420, 0, 4.5, 1.6);
      const globe = mesh(new SphereGeometry(0.06, 20, 14), material, 0, 0.85, 0);
      globe.castShadow = false;
      light.position.set(0, 1.0, 0.18);
      b.add(globe, light);
      return { material, light, phase: i * 0.9 };
    });

    const posts = LAMPS.map(([x, z], i) => {
      const p = i ? post.clone() : post;
      p.position.set(x, 0.1, z);
      p.rotation.y = x < 0 ? Math.PI / 2 : -Math.PI / 2;
      scene.add(p);
      const inward = x < 0 ? 0.12 : -0.12;
      const bulb = new MeshStandardMaterial({ name: "bulb", color: 0x241a10, emissive: 0xffc27a, emissiveIntensity: 0 });
      const pane = new MeshStandardMaterial({ name: "glass", color: 0x1a1a18, emissive: 0xffbe78, emissiveIntensity: 0, roughness: 0.15, transparent: true, opacity: 0.55 });
      p.traverse((m) => {
        if (!m.isMesh) return;
        if (/bulb/.test(m.material.name)) m.material = bulb;
        if (/glass/.test(m.material.name)) {
          // Old glass glows a little with the lamp behind it.
          m.material = pane;
          m.castShadow = false;
        }
      });
      // Only the lamps near the reader need shadows of their own.
      const light = lamp(scene, { at: [x + inward, 3.42, z], to: [x * 0.45, 0, z + 0.2], colour: 0xffc286, power: 170, angle: 0.95, haze: 0.85, shadow: i < 3 ? 1024 : 0, reach: 9, length: 3.7 });
      return { light, bulb, pane };
    });
    const moon = new DirectionalLight(0x86abc8, 1.1);
    moon.position.set(-5, 8, -12);
    scene.add(moon);
    for (const z of [-3, -13, -23]) specks(scene, { count: 260, centre: [0, 1.7, z], spread: [3.6, 1.7, 5], strength: 0.4 });

    return (t, time) => {
      posts.forEach(({ light, bulb, pane }, i) => {
        const on = LIT[i] < 0 ? 1 : during(t, LIT[i], LIT[i] + 0.3);
        // A discharge lamp stutters before it settles.
        const strike = on > 0 && on < 1 ? (drift(time * 16, i) > 0.1 - on ? 1 : 0.12) : 1;
        const k = on * strike * (0.97 + 0.03 * drift(time * 4, i + 20));
        light.set(k);
        bulb.emissiveIntensity = 30 * k;
        pane.emissiveIntensity = 2.2 * k;
      });
      const clear = during(t, 2.25, 2.85);
      blocks.forEach((b, i) => {
        const side = i === 0 ? -1 : 1;
        b.position.x = lerp(AT[i], side * (i === 1 ? 3.6 : i ? 3.4 : 2.5), clear);
        b.position.z = lerp(-11.6 + Math.abs(i - 1) * 0.12, i === 1 ? -13.4 : -11.4, clear);
        b.rotation.y = lerp((i - 1) * 0.07, side * 1.45, clear);
      });
      amber.forEach(({ material, light, phase }) => {
        const blink = Math.max(0, Math.sin(time * 3 + phase)) ** 2 * during(t, 0.5, 1.2) * (1 - clear * 0.8);
        material.emissiveIntensity = blink * 9;
        light.intensity = blink * 5;
      });
      const pulse = Math.max(0, Math.sin(time * 2.2)) ** 3;
      container.lens.emissiveIntensity = 0.8 + pulse * 7;
      container.beacon.intensity = 0.6 + pulse * 7;
      container.tube.emissiveIntensity = 0;
    };
  },
}));
