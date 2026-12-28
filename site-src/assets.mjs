// Downloads the scanned materials, objects and lighting from Poly Haven (all CC0) and packs them
// for the web into ../site/3d. Run with `npm run assets`; the results are committed.
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { promisify } from "node:util";
import sharp from "sharp";
import { FloatType } from "three";
import { HDRLoader } from "three/examples/jsm/loaders/HDRLoader.js";

const run = promisify(execFile);
const RAW = process.env.RAW_DIR ?? path.join(import.meta.dirname, ".raw");
const OUT = path.join(import.meta.dirname, "../site/3d");
const cliRoot = path.join(import.meta.dirname, "node_modules/@gltf-transform/cli");
const CLI = path.join(cliRoot, Object.values(JSON.parse(fs.readFileSync(`${cliRoot}/package.json`)).bin)[0]);

const MATERIALS = {
  green_metal_rust: 1024, metal_plate_02: 512, rusty_metal_02: 512, concrete_floor_worn_001: 1024,
  asphalt_02: 1024, wooden_rough_planks: 1024,
};
// Texture size, then how much of the geometry to keep.
const OBJECTS = {
  concrete_road_barrier: [1024, 0.2], hand_truck: [512, 0.7], Barrel_01: [512, 1], wooden_crate_02: [512, 1],
  hanging_industrial_lamp: [512, 1], drawer_cabinet: [1024, 0.6], Camera_01: [1024, 0.7],
  book_encyclopedia_set_01: [1024, 0.35], chess_set: [512, 0.45], metal_toolbox: [512, 1],
  security_light: [512, 1], street_lamp_01: [512, 0.5], classic_laptop: [1024, 1],
  desk_lamp_arm_01: [512, 0.6], binder_notebook: [512, 0.6],
};
const LIGHTING = ["night_bridge", "abandoned_workshop_02"];

// `name` can come from the API, so it must stay inside `folder`, and the bytes must match the listed hash.
async function download({ url, md5 }, folder, name) {
  const root = path.resolve(RAW, folder), file = path.resolve(root, name);
  if (!file.startsWith(root + path.sep)) throw new Error(`file name leaves its folder: ${name}`);
  const { protocol, hostname } = new URL(url);
  if (protocol !== "https:" || hostname !== "dl.polyhaven.org") throw new Error(`unexpected download address: ${url}`);
  if (fs.existsSync(file)) return file;
  fs.mkdirSync(path.dirname(file), { recursive: true });
  for (let tries = 3; ; ) {
    try {
      const response = await fetch(url, { signal: AbortSignal.timeout(45000) });
      if (!response.ok) throw new Error(`${response.status} for ${url}`);
      const bytes = Buffer.from(await response.arrayBuffer());
      if (createHash("md5").update(bytes).digest("hex") !== md5) throw new Error(`wrong hash for ${url}`);
      fs.writeFileSync(file, bytes);
      return file;
    } catch (error) {
      if (!--tries) throw error;
    }
  }
}
const listing = async (id) => (await fetch(`https://api.polyhaven.com/files/${id}`)).json();

async function material(id, size) {
  const files = await listing(id);
  for (const [key, short] of [["Diffuse", "diff"], ["nor_gl", "nor"], ["arm", "arm"]]) {
    const raw = await download(files[key]["1k"].jpg, "tex", `${id}_${short}.jpg`);
    await sharp(raw).resize(size).webp({ quality: short === "nor" ? 86 : 76 }).toFile(`${OUT}/${id}_${short}.webp`);
  }
}

async function object(id, [size, keep]) {
  const gltf = (await listing(id)).gltf["1k"].gltf;
  const raw = await download(gltf, `mod/${id}`, `${id}.gltf`);
  for (const [name, file] of Object.entries(gltf.include)) await download(file, `mod/${id}`, name);
  await run(process.execPath, [
    CLI, "optimize", raw, `${OUT}/${id}.glb`,
    "--compress", "meshopt", "--texture-compress", "webp", "--texture-size", String(size),
    "--flatten", "false", "--join", "false", "--palette", "false", "--instance", "false",
    "--simplify", String(keep < 1), "--simplify-ratio", String(keep), "--simplify-error", "0.002",
  ]);
}

// Reflections are blurred anyway, so a quarter of the pixels is plenty.
async function lighting(id) {
  const raw = await download((await listing(id)).hdri["1k"].hdr, "hdr", `${id}.hdr`);
  const bytes = fs.readFileSync(raw);
  const loader = new HDRLoader().setDataType(FloatType);
  const { width, height, data } = loader.parse(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length));
  const w = width / 2, h = height / 2;
  const out = Buffer.alloc(w * h * 4);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const rgb = [0, 1, 2].map((c) => {
        let sum = 0;
        for (const [dx, dy] of [[0, 0], [1, 0], [0, 1], [1, 1]]) sum += data[((y * 2 + dy) * width + x * 2 + dx) * 4 + c];
        return sum / 4;
      });
      const top = Math.max(...rgb);
      if (top < 1e-9) continue;
      const exponent = Math.ceil(Math.log2(top) + 1e-6);
      rgb.forEach((v, c) => (out[(y * w + x) * 4 + c] = Math.min(255, (v / 2 ** exponent) * 256)));
      out[(y * w + x) * 4 + 3] = exponent + 128;
    }
  }
  const head = `#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y ${h} +X ${w}\n`;
  fs.writeFileSync(`${OUT}/${id}.hdr`, Buffer.concat([Buffer.from(head), out]));
}

fs.mkdirSync(OUT, { recursive: true });
const jobs = [
  ...Object.entries(MATERIALS).map(([id, size]) => [id, () => material(id, size)]),
  ...Object.entries(OBJECTS).map(([id, options]) => [id, () => object(id, options)]),
  ...LIGHTING.map((id) => [id, () => lighting(id)]),
];
await Promise.all(Array.from({ length: 4 }, async () => {
  for (let job; (job = jobs.shift()); ) {
    await job[1]().catch((error) => { console.error(job[0], error.message.slice(0, 400)); process.exitCode = 1; });
  }
}));
