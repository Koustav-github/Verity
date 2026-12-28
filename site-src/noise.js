// One block of noise, made once and shared by every shader here. Reading it from a texture rather
// than working it out per pixel is what keeps the shaders quick to start on Windows.
import { Data3DTexture, LinearFilter, RGFormat, RepeatWrapping } from "three";

// A fixed seed, so every visitor sees the same scene.
let seed = 7;
export const random = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;

// Red holds single noise, green two layers of it, both repeating every 16 units.
const SPAN = 16, SIDE = SPAN * 4;
const smooth = (f) => f * f * (3 - 2 * f);
function lattice(period) {
  const v = Float32Array.from({ length: period ** 3 }, random);
  return (x, y, z) => {
    const i = Math.floor(x), j = Math.floor(y), k = Math.floor(z);
    const a = smooth(x - i), b = smooth(y - j), c = smooth(z - k);
    let sum = 0;
    for (let n = 0; n < 8; n++) {
      const dx = n & 1, dy = (n >> 1) & 1, dz = n >> 2;
      sum += v[((i + dx) % period) + period * (((j + dy) % period) + period * ((k + dz) % period))] * (dx ? a : 1 - a) * (dy ? b : 1 - b) * (dz ? c : 1 - c);
    }
    return sum;
  };
}
const broad = lattice(SPAN), finer = lattice(SPAN * 2);
const texels = new Uint8Array(SIDE ** 3 * 2);
for (let z = 0, at = 0; z < SIDE; z++) for (let y = 0; y < SIDE; y++) for (let x = 0; x < SIDE; x++) {
  const one = broad(x / 4, y / 4, z / 4), two = finer(x / 2, y / 2, z / 2);
  texels[at++] = one * 255;
  texels[at++] = ((one * 2 + two) / 3) * 255;
}
const block = new Data3DTexture(texels, SIDE, SIDE, SIDE);
block.format = RGFormat;
block.minFilter = block.magFilter = LinearFilter;
block.wrapS = block.wrapT = block.wrapR = RepeatWrapping;
block.unpackAlignment = 1;
block.needsUpdate = true;
export const noiseMap = { value: block };

export const NOISE = /* glsl */ `
#ifndef VERITY_NOISE
#define VERITY_NOISE
uniform mediump sampler3D uNoise;
float vhash(vec3 p) {
  p = fract(p * vec3(.1031, .1030, .0973));
  p += dot(p, p.yxz + 33.33);
  return fract((p.x + p.y) * p.z);
}
float vnoise(vec3 p) { return textureLod(uNoise, p / 16., 0.).r; }
float fbm(vec3 p) { return textureLod(uNoise, p / 16., 0.).g * .8 + textureLod(uNoise, p * .2576 + .37, 0.).g * .2; }
#endif
`;

const hash = (n) => {
  const s = Math.sin(n * 127.1) * 43758.5453;
  return s - Math.floor(s);
};
/** Smooth noise between -1 and 1. Hand shake, swinging cables and failing bulbs all use it. */
export function drift(t, seed = 0) {
  const at = (x) => {
    const i = Math.floor(x), f = x - i, k = f * f * (3 - 2 * f);
    return hash(i + seed * 57) * (1 - k) + hash(i + 1 + seed * 57) * k;
  };
  return (at(t) * 0.65 + at(t * 2.1 + 9) * 0.35) * 2 - 1;
}
