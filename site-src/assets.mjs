// Downloads the scanned materials and objects from Poly Haven (all CC0) and packs them
// for the web into ../site/3d. Run with `npm run assets`; the results are committed.
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { promisify } from "node:util";
import sharp from "sharp";

const run = promisify(execFile);
const RAW = process.env.RAW_DIR ?? path.join(import.meta.dirname, ".raw");
const OUT = path.join(import.meta.dirname, "../site/3d");
const cliRoot = path.join(import.meta.dirname, "node_modules/@gltf-transform/cli");
const CLI = path.join(cliRoot, Object.values(JSON.parse(fs.readFileSync(`${cliRoot}/package.json`)).bin)[0]);

const MATERIALS = {
  green_metal_rust: 512, metal_plate_02: 256, rusty_metal_02: 512, concrete_floor_worn_001: 512,
  asphalt_02: 512, wooden_rough_planks: 512,
};
// Texture size, then how much of the geometry to keep. Small, because the wait for a scene is
// mostly the wait for these.
const OBJECTS = {
  concrete_road_barrier: [256, 0.1], hand_truck: [256, 0.4], Barrel_01: [256, 0.6], wooden_crate_02: [256, 0.6],
  hanging_industrial_lamp: [256, 0.5], drawer_cabinet: [512, 0.4], Camera_01: [512, 0.3],
  book_encyclopedia_set_01: [512, 0.2], chess_set: [256, 0.25], metal_toolbox: [256, 0.5],
  security_light: [256, 0.4], street_lamp_01: [256, 0.3], classic_laptop: [512, 0.7],
  desk_lamp_arm_01: [256, 0.4], binder_notebook: [256, 0.4],
};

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
    await sharp(raw).resize(size).webp({ quality: short === "nor" ? 78 : 70 }).toFile(`${OUT}/${id}_${short}.webp`);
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
    "--simplify", String(keep < 1), "--simplify-ratio", String(keep), "--simplify-error", "0.004",
  ]);
}

fs.mkdirSync(OUT, { recursive: true });
const jobs = [
  ...Object.entries(MATERIALS).map(([id, size]) => [id, () => material(id, size)]),
  ...Object.entries(OBJECTS).map(([id, options]) => [id, () => object(id, options)]),
];
await Promise.all(Array.from({ length: 4 }, async () => {
  for (let job; (job = jobs.shift()); ) {
    await job[1]().catch((error) => { console.error(job[0], error.message.slice(0, 400)); process.exitCode = 1; });
  }
}));
