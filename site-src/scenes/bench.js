// Model types: one workbench, and a real object for each kind of model. Drawers for rows and
// columns, a camera for images, books for documents, chess for a series of moves.
import { perform } from "../perform.js";
import { MathUtils, MeshStandardMaterial, PlaneGeometry, PointLight, Mesh, ShaderMaterial, AdditiveBlending } from "three";
import { drift, NOISE, noiseMap } from "../noise.js";
import { box, createStage, lamp, mesh, object, scanned, specks, weather } from "../stage.js";

const { lerp, smoothstep: during } = MathUtils;
const GAP = 3.2;

perform((view) => createStage(view, {
  lighting: "abandoned_workshop_02", ambience: 0.34, sky: 0x0d0f10, haze: 0.075, exposure: 1.25, bloom: 0.28,
  shots: [
    [[-2.6, 0.92, 1.95], [1.2, 0.36, -0.05], 1.25],
    [[-0.5, 0.72, 1.95], [0, 0.32, 0], 1.25],
    [[GAP - 0.5, 0.5, 1.35], [GAP, 0.15, 0], 1.3],
    [[GAP * 2 - 0.35, 0.55, 1.75], [GAP * 2, 0.17, 0], 1.25],
    [[GAP * 3 - 0.55, 0.72, 1.35], [GAP * 3, 0.07, 0], 1.3],
    [[GAP * 3 + 2.5, 1.05, 4.0], [GAP * 2 + 0.4, 0.3, -0.1], 1.4],
  ],
  async build({ scene }) {
    const [wood, plaster, steel] = await Promise.all([
      scanned("wooden_rough_planks", { size: 1.5, color: 0xa9907a }).then((m) => weather(m, { grime: 0.6, damp: 0.25, scale: 1.2 })),
      scanned("concrete_floor_worn_001", { size: 2.4, color: 0x8b8a86, metalness: 0 }).then((m) => weather(m, { grime: 0.8, streaks: 0.7, scale: 0.7 })),
      scanned("green_metal_rust", { size: 0.9, color: 0x39464a, metalness: 0.6 }).then((m) => weather(m, { rust: 0.34, scale: 2 })),
    ]);
    const [cabinet, camera, books, chess, shade, toolbox, notebook] = await Promise.all([
      object("drawer_cabinet", 0.62), object("Camera_01", 0.24), object("book_encyclopedia_set_01", 0.34), object("chess_set", 0.12),
      object("hanging_industrial_lamp", 0.62), object("metal_toolbox", 0.2), object("binder_notebook", 0.035),
    ]);
    const long = GAP * 3 + 9;
    for (const [i, z] of [-0.42, -0.02, 0.38].entries()) scene.add(box(long, 0.07, 0.392, wood, GAP * 1.5, -0.036 - i * 0.002, z));
    scene.add(box(long, 0.1, 0.04, steel, GAP * 1.5, -0.12, 0.56));
    const wall = box(long, 7, 0.1, plaster, GAP * 1.5, 1.6, -1.25);
    wall.renderOrder = 1; // drawn after everything in front of it
    scene.add(wall);

    cabinet.position.set(0, 0, -0.1);
    camera.position.set(GAP, 0, 0);
    books.position.set(GAP * 2 - 0.18, 0, 0);
    chess.position.set(GAP * 3, 0, 0);
    toolbox.position.set(GAP + 1.25, 0, -0.25);
    toolbox.rotation.y = -0.4;
    notebook.position.set(1.15, 0, 0.12);
    notebook.rotation.y = 0.35;
    scene.add(cabinet, camera, books, chess, toolbox, notebook);

    const bulb = new MeshStandardMaterial({ color: 0x332211, emissive: 0xffc890, emissiveIntensity: 6 });
    const stations = [0, 1, 2, 3].map((i) => {
      const hood = i ? shade.clone() : shade;
      hood.position.set(GAP * i + 0.12, 1.5, 0.05);
      scene.add(hood);
      const glowing = bulb.clone();
      const disc = mesh(new PlaneGeometry(0.13, 0.13), glowing, GAP * i + 0.12, 1.515, 0.05);
      disc.rotation.x = Math.PI / 2;
      disc.castShadow = false;
      scene.add(disc);
      const light = lamp(scene, { at: [GAP * i + 0.12, 1.51, 0.05], to: [GAP * i, 0, 0.0], colour: 0xffcf9e, power: [15, 15, 13, 5.5][i], angle: 0.72, haze: 0.6, reach: 4, blur: 9 });
      return { light, glowing };
    });
    const fill = new PointLight(0x8fc4d8, 0, 3.2, 1.6);
    scene.add(fill);
    specks(scene, { count: 700, centre: [GAP * 1.5, 0.75, 0.2], spread: [GAP * 2.2, 0.8, 0.7], size: 0.4, strength: 0.4 });

    const flash = new PointLight(0xe8f3ff, 0, 5, 1.4);
    flash.position.set(GAP - 0.05, 0.36, 0.45);
    // What the camera sees: a cone of light with the haze moving in it.
    const view = new ShaderMaterial({
      transparent: true, depthWrite: false, blending: AdditiveBlending,
      uniforms: { uNoise: noiseMap, uOn: { value: 0 }, uTime: { value: 0 } },
      vertexShader: "varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }",
      fragmentShader: `varying vec2 vUv; uniform float uOn, uTime; ${NOISE}
        void main() { vec2 p = abs(vUv - .5) * 2.; float edge = max(p.x, p.y);
          float frame = smoothstep(.93, .95, edge) * step(edge, .985) * step(.62, min(p.x, p.y) + .0);
          gl_FragColor = vec4(vec3(.3, .95, .75) * frame * uOn * (.8 + .4 * vnoise(vec3(vUv * 30., uTime * 6.))), 1.); }`,
    });
    const finder = new Mesh(new PlaneGeometry(0.42, 0.34), view);
    finder.position.set(GAP, 0.13, 0.24);
    scene.add(flash, finder);

    const drawers = [1, 2, 3, 4].map((n) => cabinet.part(`drawer_cabinet_drawer_0${n}`)).filter(Boolean);
    const shut = drawers.map((d) => d.position.z);
    const volumes = [];
    books.traverse((o) => /book\d+$/.test(o.name) && volumes.push([o, o.position.clone()]));
    // 1. e4 e5 2. Nf3 Nc6 3. Bc4: each piece lifts, crosses and lands as the reader scrolls.
    const pieces = [];
    chess.traverse((o) => /^piece_/.test(o.name) && !o.parent.name.startsWith("piece_") && pieces.push(o));
    const square = 0.058;
    const find = (kind, file, rank) => {
      const x = (file - 3.5) * square, z = (rank - 3.5) * square;
      return pieces.filter((p) => p.name.includes(kind)).sort((a, b) => Math.hypot(a.position.x - x, a.position.z - z) - Math.hypot(b.position.x - x, b.position.z - z))[0];
    };
    const moves = [["pawn_white", 4, 1, 0, 2], ["pawn_black", 4, 6, 0, -2], ["knight_white", 6, 0, -1, 2], ["knight_black", 1, 7, 1, -2], ["bishop_white", 5, 0, -3, 3]]
      .map(([kind, file, rank, dx, dz]) => ({ piece: find(kind, file, rank), dx: dx * square, dz: dz * square }))
      .filter((m) => m.piece).map((m) => ({ ...m, home: m.piece.position.clone() }));

    return (t, time, view3d) => {
      stations.forEach(({ light, glowing }, i) => {
        const near = 1 - during(Math.abs(t - (i + 1)), 0.45, 1.15);
        const all = Math.max(1 - during(t, 0.2, 0.9), during(t, 4.2, 4.9)) * 0.75;
        const k = Math.max(near, all, 0.05) * (0.97 + 0.03 * drift(time * 6, i));
        light.set(k);
        glowing.emissiveIntensity = 6 * k;
      });
      drawers.forEach((d, i) => {
        const k = during(t, 0.42 + i * 0.14, 0.78 + i * 0.14) - 0.8 * during(t, 1.4 + i * 0.05, 1.8);
        d.position.z = shut[i] + [0.3, 0.2, 0.36, 0.14][i] * k;
      });
      camera.rotation.y = lerp(-1.5, 0.35, during(t, 1.35, 2.05)) + during(t, 2.2, 2.9) * 0.5;
      const aim = during(t, 1.7, 2.0) * (1 - during(t, 2.3, 2.5));
      view.uniforms.uOn.value = aim;
      view.uniforms.uTime.value = time;
      finder.visible = aim > 0.01;
      flash.intensity = Math.max(0, 1 - Math.abs(t - 2.12) / 0.05) * 26;
      volumes.forEach(([book, home], i) => {
        const pull = [2, 5, 8].indexOf(i);
        const k = pull < 0 ? 0 : during(t, 2.5 + pull * 0.16, 2.85 + pull * 0.16) - 0.4 * during(t, 3.4, 3.8);
        book.position.z = home.z + k * [0.085, 0.13, 0.06][Math.max(pull, 0)];
        book.rotation.x = k * 0.07;
      });
      moves.forEach(({ piece, home, dx, dz }, i) => {
        const k = during(t, 3.5 + i * 0.15, 3.68 + i * 0.15);
        piece.position.set(home.x + dx * k, home.y + Math.sin(k * Math.PI) * 0.055, home.z + dz * k);
      });
      chess.rotation.y = 0.5 - during(t, 3.4, 4.4) * 0.35;
      fill.position.set(view3d.at.x + 1.2, 0.7, 0.9);
      fill.intensity = 0.55;
    };
  },
}));
