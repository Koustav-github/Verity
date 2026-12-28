// Docs: somebody's desk, late. The lamp flickers on, the laptop opens and the first upload runs.
import { Group, MathUtils, MeshBasicMaterial, PlaneGeometry, PointLight, Mesh, CanvasTexture, SRGBColorSpace } from "three";
import { drift } from "../noise.js";
import { box, createStage, lamp, object, scanned, specks, weather } from "../stage.js";

const { lerp, smoothstep: during } = MathUtils;
const LINES = [
  ["$ verity login", "#e9efec"], ["Email: priya@example.com", "#93a39d"], ["Password:", "#93a39d"], ["Logged in.", "#6fe3c2"], ["", ""],
  ["$ python train.py", "#e9efec"], ["identified   classifier", "#93a39d"], ["evaluated    pass", "#6fe3c2"], ["status       production", "#6fe3c2"],
];

export const createDesk = (canvas) => createStage(canvas, {
  lighting: "abandoned_workshop_02", ambience: 0.16, sky: 0x0c0f11, haze: 0.08, exposure: 1.3, bloom: 0.3,
  shots: [[[-0.62, 0.66, 1.75], [0.1, 0.2, -0.05], 1.55], [[-0.2, 0.42, 1.05], [0.06, 0.22, -0.1], 1.6]],
  async build({ scene }) {
    const [wood, plaster, laptop, lampModel, notebook, books] = await Promise.all([
      scanned("wooden_rough_planks", { size: 1.3, color: 0x8f7762 }).then((m) => weather(m, { grime: 0.5, damp: 0.3, scale: 1.2 })),
      scanned("concrete_floor_worn_001", { size: 2.2, color: 0x7d7c79, metalness: 0 }).then((m) => weather(m, { grime: 0.9, streaks: 0.6, scale: 0.8 })),
      object("classic_laptop"), object("desk_lamp_arm_01", 0.62), object("binder_notebook", 0.022), object("book_encyclopedia_set_01", 0.24),
    ]);
    for (const [i, z] of [-0.5, -0.1, 0.3].entries()) scene.add(box(6, 0.06, 0.393, wood, 0, -0.031 - i * 0.0015, z));
    scene.add(box(8, 5, 0.1, plaster, 0, 1.5, -1.0));
    laptop.scale.setScalar(0.9);
    laptop.rotation.y = -0.2;
    lampModel.position.set(0.52, 0, -0.32);
    lampModel.rotation.y = -0.9;
    notebook.position.set(-0.42, 0, 0.16);
    notebook.rotation.y = 0.4;
    books.position.set(-0.75, 0, -0.45);
    scene.add(laptop, lampModel, notebook, books);

    const screen = document.createElement("canvas");
    screen.width = 1024;
    screen.height = 768;
    const ctx = screen.getContext("2d");
    const picture = new CanvasTexture(screen);
    picture.colorSpace = SRGBColorSpace;
    picture.anisotropy = 8;
    let typed = -1;
    const type = (count) => {
      if (count === typed) return;
      typed = count;
      ctx.fillStyle = "#07100e";
      ctx.fillRect(0, 0, 1024, 768);
      ctx.font = "500 46px 'IBM Plex Mono', monospace";
      let left = count;
      LINES.forEach(([text, colour], i) => {
        if (left < 0) return;
        ctx.fillStyle = colour || "#fff";
        ctx.fillText(text.slice(0, left), 56, 92 + i * 70);
        if (left < text.length || i === LINES.length - 1) ctx.fillRect(56 + ctx.measureText(text.slice(0, left)).width + 6, 54 + i * 70, 22, 46);
        left -= text.length + 6;
      });
      picture.needsUpdate = true;
    };
    // Compression recentres each part, so the lid gets a hinge where the real one is.
    const lid = new Group(), body = laptop.children[0];
    lid.position.set(0, 0.088, -0.213);
    body.add(lid);
    body.updateMatrixWorld(true);
    lid.attach(laptop.part("classic_laptop_screen"));
    const light = lamp(scene, { at: [0.36, 0.6, -0.16], to: [0.1, 0, 0.1], colour: 0xffc48c, power: 6, angle: 0.85, haze: 0.45, reach: 2.6, blur: 8, shadow: 2048 });
    const spill = new PointLight(0x7fe8cf, 0, 1.4, 1.5);
    spill.position.set(-0.04, 0.24, 0.1);
    scene.add(spill);
    specks(scene, { count: 260, centre: [0, 0.4, 0], spread: [1.2, 0.45, 0.6], size: 0.22, strength: 0.4 });

    const glass = new Mesh(new PlaneGeometry(0.445, 0.362), new MeshBasicMaterial({ map: picture, transparent: true }));
    glass.position.set(0, 0.2415, 0.0085);
    lid.add(glass);
    let began = null;
    return (t, time) => {
      began ??= time;
      const since = time - began;
      const struck = since > 0.5 ? (since < 1.3 ? (drift(since * 18, 3) > -0.1 ? 1 : 0.08) : 1) : 0;
      light.set(struck * (0.98 + 0.02 * drift(time * 5, 2)));
      const open = during(since, 1.1, 2.6);
      lid.rotation.x = lerp(1.55, -0.12, open);
      const on = during(since, 2.4, 2.8);
      glass.material.opacity = on;
      glass.material.color.setScalar(on * (0.95 + 0.05 * drift(time * 20, 5)));
      spill.intensity = on * 0.35;
      type(Math.floor(Math.max(0, since - 2.8) * 22));
    };
  },
});
