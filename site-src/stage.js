// Everything the scenes share: renderer, scanned materials, weathering, fog, wet ground, light
// shafts, ambient occlusion and film finish. The scans are CC0, from polyhaven.com.
import {
  AdditiveBlending, BoxGeometry, BufferAttribute, BufferGeometry, CanvasTexture, Color, ConeGeometry, DoubleSide,
  EquirectangularReflectionMapping, FogExp2, Group, HalfFloatType, MathUtils, Matrix4, Mesh, MeshStandardMaterial,
  NoColorSpace, NoToneMapping, PCFShadowMap, PerspectiveCamera, PlaneGeometry, PMREMGenerator, Points, RepeatWrapping, Scene,
  ShaderChunk, ShaderMaterial, SpotLight, SRGBColorSpace, Texture, Vector2, Vector3, WebGLRenderer, WebGLRenderTarget,
} from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { HDRLoader } from "three/examples/jsm/loaders/HDRLoader.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { ShaderPass } from "three/examples/jsm/postprocessing/ShaderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { N8AOPass } from "n8ao";
import { NOISE, noiseMap, random } from "./noise.js";

const { lerp } = MathUtils;
const FILES = "/3d/";
const clock = { value: 0 };

/* Fog that lies thicker near the ground and in patches, instead of three's even haze. */
ShaderChunk.fog_pars_vertex = "#ifdef USE_FOG\n varying float vFogDepth; varying vec3 vFogAt;\n#endif";
ShaderChunk.fog_vertex = "#ifdef USE_FOG\n vFogDepth = -mvPosition.z; vFogAt = (modelMatrix * vec4(transformed, 1.)).xyz;\n#endif";
ShaderChunk.fog_pars_fragment = `#ifdef USE_FOG
  uniform vec3 fogColor; varying float vFogDepth; varying vec3 vFogAt;
  #ifdef FOG_EXP2
    uniform float fogDensity;
  #else
    uniform float fogNear; uniform float fogFar;
  #endif
  ${NOISE}
#endif`;
ShaderChunk.fog_fragment = `#ifdef USE_FOG
  #ifdef FOG_EXP2
    float patchy = .55 + .9 * vnoise(vFogAt * vec3(.45, .9, .45));
    float low = 1. + 1.5 * exp(-max(vFogAt.y, 0.) * 1.3);
    float d = fogDensity * vFogDepth;
    float fogFactor = 1. - exp(-d * d * patchy * low);
  #else
    float fogFactor = smoothstep(fogNear, fogFar, vFogDepth);
  #endif
  gl_FragColor.rgb = mix(gl_FragColor.rgb, fogColor, fogFactor);
#endif`;

/* Loading */
const fetched = new Map();
// Decoded off the drawing thread, and turned the way up that WebGL expects.
async function picture(url) {
  const blob = await (await fetch(url)).blob();
  const texture = new Texture(await createImageBitmap(blob, { imageOrientation: "flipY", colorSpaceConversion: "none", premultiplyAlpha: "none" }));
  texture.flipY = false;
  texture.needsUpdate = true;
  return texture;
}
// Copies share one image, so each scan goes to the graphics card once however many parts use it.
async function scan(name, space) {
  if (!fetched.has(name)) fetched.set(name, picture(`${FILES}${name}.webp`));
  const copy = (await fetched.get(name)).clone();
  copy.colorSpace = space;
  copy.wrapS = copy.wrapT = RepeatWrapping;
  copy.anisotropy = 2; // more than this costs a laptop's graphics chip several milliseconds
  return copy;
}
const gltf = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);

/** One scanned surface as a material: colour, normals, and occlusion/roughness/metalness. */
export async function scanned(id, { size = 1, ...options } = {}) {
  const [map, normalMap, arm] = await Promise.all([
    scan(`${id}_diff`, SRGBColorSpace), scan(`${id}_nor`, NoColorSpace), scan(`${id}_arm`, NoColorSpace),
  ]);
  for (const t of [map, normalMap, arm]) t.repeat.setScalar(1 / size);
  return new MeshStandardMaterial({ map, normalMap, roughnessMap: arm, metalnessMap: arm, aoMap: arm, roughness: 1, metalness: 1, ...options });
}

/** A scanned object, standing on the ground and scaled to a height in metres. */
export async function object(id, height) {
  const { scene } = await gltf.loadAsync(`${FILES}${id}.glb`);
  scene.traverse((m) => m.isMesh && (m.castShadow = m.receiveShadow = true));
  const group = new Group();
  group.add(scene);
  if (height) {
    const { min, max } = boundsOf(scene);
    const k = height / (max.y - min.y);
    scene.scale.multiplyScalar(k);
    scene.position.y -= min.y * k;
  }
  group.part = (name) => scene.getObjectByName(name);
  return group;
}
function boundsOf(root) {
  const min = new Vector3(Infinity, Infinity, Infinity), max = min.clone().negate(), p = new Vector3();
  root.updateMatrixWorld(true);
  root.traverse((m) => {
    if (!m.isMesh) return;
    m.geometry.computeBoundingBox();
    const b = m.geometry.boundingBox;
    for (let i = 0; i < 8; i++) {
      p.set(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z).applyMatrix4(m.matrixWorld);
      min.min(p);
      max.max(p);
    }
  });
  return { min, max };
}

/** Lays texture out in metres, so a scan keeps its real scale whatever the part's size. */
export function metres(geometry, turn = false) {
  const p = geometry.attributes.position, n = geometry.attributes.normal;
  const uv = new Float32Array(p.count * 2), from = random() * 5;
  for (let i = 0; i < p.count; i++) {
    const ax = Math.abs(n.getX(i)), ay = Math.abs(n.getY(i)), az = Math.abs(n.getZ(i));
    let u = p.getX(i), v = p.getY(i);
    if (ax > ay && ax > az) u = p.getZ(i);
    else if (ay > az) v = p.getZ(i);
    uv[i * 2] = (turn ? v : u) + from;
    uv[i * 2 + 1] = (turn ? u : v) + from * 1.7;
  }
  geometry.setAttribute("uv", new BufferAttribute(uv, 2));
  return geometry;
}
export function mesh(geometry, material, x = 0, y = 0, z = 0) {
  const m = new Mesh(geometry, material);
  m.position.set(x, y, z);
  m.castShadow = m.receiveShadow = true;
  return m;
}
export const box = (w, h, d, material, x, y, z, turn) => mesh(metres(new BoxGeometry(w, h, d), turn), material, x, y, z);

/** Joins a group's own fixed parts, one mesh per material. Hundreds of small parts would each be
 *  sent to the graphics card on their own, several times a frame. */
export function fuse(group) {
  const kinds = new Map();
  for (const m of group.children) {
    if (!m.isMesh || m.children.length || m.material.transparent) continue;
    const key = `${m.material.uuid}${m.castShadow}${Object.keys(m.geometry.attributes)}`;
    kinds.set(key, [...(kinds.get(key) ?? []), m]);
  }
  for (const parts of kinds.values()) {
    if (parts.length < 2) continue;
    const joined = mergeGeometries(parts.map((m) => {
      m.updateMatrix();
      return (m.geometry.index ? m.geometry.toNonIndexed() : m.geometry.clone()).applyMatrix4(m.matrix);
    }));
    const whole = new Mesh(joined, parts[0].material);
    whole.castShadow = parts[0].castShadow;
    whole.receiveShadow = parts[0].receiveShadow;
    group.remove(...parts);
    group.add(whole);
  }
  return group;
}

export function drawn(w, h, draw) {
  const canvas = new OffscreenCanvas(w, h);
  draw(canvas.getContext("2d"), w, h);
  const map = new CanvasTexture(canvas);
  map.colorSpace = SRGBColorSpace;
  map.anisotropy = 8;
  return map;
}

/* Weathering. Noise decides where a surface is grimy, streaked, rusted or damp, so no two parts
   look the same and nothing is evenly clean. `rust` and `heat` can be animated. */
export function weather(material, { grime = 0.5, streaks = 0, rust = 0, damp = 0, scale = 1, heat = 0, lettering = null } = {}) {
  const u = {
    uGrime: { value: grime }, uStreaks: { value: streaks }, uRust: { value: rust }, uDamp: { value: damp },
    uScale: { value: scale }, uHeat: { value: heat }, uTime: clock, uNoise: noiseMap, uLetters: { value: lettering },
  };
  material.userData.wear = u;
  material.customProgramCacheKey = () => `weather${lettering ? "L" : ""}`;
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, u);
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", `#include <common>\nvarying vec3 vAt; varying vec3 vWorld; ${lettering ? "attribute vec2 sheet; varying vec2 vSheet;" : ""}`)
      .replace("#include <begin_vertex>", `#include <begin_vertex>\nvAt = position; vWorld = (modelMatrix * vec4(position, 1.)).xyz; ${lettering ? "vSheet = sheet;" : ""}`);
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>
        varying vec3 vAt; varying vec3 vWorld;
        uniform float uGrime, uStreaks, uRust, uDamp, uScale, uHeat, uTime;
        ${lettering ? "uniform sampler2D uLetters; varying vec2 vSheet;" : ""}
        ${NOISE}
        float gRust, gWet;`)
      .replace("#include <map_fragment>", `#include <map_fragment>
        vec3 at = vAt * uScale;
        float broad = fbm(at * 1.7 + 3.), fine = fbm(at * 9. + 11.);
        ${lettering ? `float ink = texture2D(uLetters, vSheet).a * smoothstep(.24, .42, fine * .6 + broad * .5);
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.70, .72, .68), ink * .92);` : ""}
        diffuseColor.rgb *= mix(1., .45 + .8 * broad, uGrime);
        float run = fbm(vec3(at.x * 16., at.y * .9, at.z * 16.));
        diffuseColor.rgb *= 1. - uStreaks * smoothstep(.48, .75, run) * .75;
        float splash = exp(-max(vWorld.y, 0.) * 5.) * uGrime;
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(.035, .03, .024), splash * (.35 + .5 * fine));
        gRust = smoothstep(1.05 - uRust, 1.17 - uRust, broad * .72 + fine * .4);
        vec3 oxide = mix(vec3(.035, .015, .008), vec3(.19, .072, .026), fbm(at * 22.));
        diffuseColor.rgb = mix(diffuseColor.rgb, oxide, gRust);
        gWet = uDamp * smoothstep(.42, .62, fbm(at * 2.6 + 40.));
        diffuseColor.rgb *= 1. - .45 * gWet;`)
      .replace("#include <roughnessmap_fragment>", `#include <roughnessmap_fragment>
        roughnessFactor = clamp(roughnessFactor * (.75 + .5 * fine), .04, 1.);
        roughnessFactor = mix(roughnessFactor, .93, gRust);
        roughnessFactor = mix(roughnessFactor, .12, gWet);`)
      .replace("#include <metalnessmap_fragment>", "#include <metalnessmap_fragment>\nmetalnessFactor *= 1. - .85 * gRust;")
      .replace("#include <normal_fragment_maps>", `#include <normal_fragment_maps>
        { // Rust stands proud of the metal and pits it.
          float lift = (gRust * .5 + gRust * fbm(at * 26.)) * .012;
          vec3 dpx = dFdx(-vViewPosition), dpy = dFdy(-vViewPosition);
          vec3 r1 = cross(dpy, normal), r2 = cross(normal, dpx);
          float det = dot(dpx, r1);
          vec3 g = sign(det) * (dFdx(lift) * r1 + dFdy(lift) * r2);
          vec3 bent = abs(det) * normal - g;
          if (dot(bent, bent) > 1e-20) normal = normalize(bent);
        }`)
      .replace("#include <emissivemap_fragment>", `#include <emissivemap_fragment>
        if (uHeat > 0.) { // Cools from the outside in, unevenly, with dark scale over the glow.
          float cell = fbm(at * 5. + vec3(0., uTime * .05, 0.));
          float h = clamp(uHeat * 1.5 - cell * 1.05, 0., 1.);
          totalEmissiveRadiance += (vec3(1., .13, .012) * h * 1.5 + vec3(1., .42, .08) * h * h * h * 1.6) * smoothstep(.12, .5, cell + h * .55);
        }`);
  };
  return material;
}

/* Wet ground. Puddles sit where the noise says, and mirror the actual scene. */
async function wetGround(id, size, { puddles, tint }) {
  const material = await scanned(id, { size: 1 });
  material.metalness = 0;
  material.color.set(tint);
  const u = { uNoise: noiseMap, uMirror: { value: null }, uMirrorMatrix: { value: new Matrix4() }, uMirrorOn: { value: 1 }, uPuddles: { value: puddles }, uTile: { value: 1 / size } };
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, u);
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vWorld; varying vec4 vMirror; uniform mat4 uMirrorMatrix;")
      .replace("#include <begin_vertex>", "#include <begin_vertex>\nvWorld = (modelMatrix * vec4(position, 1.)).xyz; vMirror = uMirrorMatrix * vec4(vWorld, 1.);");
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>
        varying vec3 vWorld; varying vec4 vMirror;
        uniform sampler2D uMirror; uniform float uMirrorOn, uPuddles; ${NOISE} float gPool, gDamp;`)
      .replace("#include <map_fragment>", `#include <map_fragment>
        float broad = fbm(vWorld * .55 + 5.);
        float level = fbm(vec3(vWorld.xz * .62, 2.)) * .8 + fbm(vec3(vWorld.xz * 2.7, 8.)) * .2;
        gPool = smoothstep(1. - uPuddles, 1.045 - uPuddles, level);
        gDamp = smoothstep(.8 - uPuddles, 1.02 - uPuddles, level);
        diffuseColor.rgb *= (.55 + .8 * broad) * mix(1., .42, gDamp) * mix(1., .45, gPool);`)
      .replace("#include <roughnessmap_fragment>", "#include <roughnessmap_fragment>\nroughnessFactor = mix(mix(roughnessFactor, .34, gDamp * .8), .05, gPool);")
      .replace("#include <normal_fragment_maps>", "vec3 flatNormal = normal;\n#include <normal_fragment_maps>\nnormal = normalize(mix(normal, flatNormal, gPool * .97));")
      .replace("#include <opaque_fragment>", `
        if (uMirrorOn > 0.) {
          vec3 eye = normalize(vViewPosition);
          float graze = pow(1. - clamp(dot(eye, flatNormal), 0., 1.), 5.);
          vec2 st = vMirror.xy / vMirror.w + (normal.xy - flatNormal.xy) * .05;
          float blur = mix(.012, .0012, gPool);
          vec3 seen = vec3(0.);
          for (int i = 0; i < 4; i++) {
            float a = float(i) * 2.4 + vhash(vWorld * 90.) * 6.283;
            seen += min(texture2D(uMirror, st + vec2(cos(a), sin(a) * 2.2) * blur * sqrt(float(i) + .5)).rgb, vec3(mix(.35, 6., gPool)));
          }
          float amount = mix(gDamp * (.03 + .35 * graze), .1 + .9 * graze, gPool);
          outgoingLight = mix(outgoingLight, seen / 4., clamp(amount * 1.5, 0., .92));
        }
        #include <opaque_fragment>`);
  };
  const ground = new Mesh(new PlaneGeometry(90, 90), material);
  const uv = ground.geometry.attributes.uv;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, (uv.getX(i) * 90) / size, (uv.getY(i) * 90) / size);
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  ground.renderOrder = 1; // last, so nothing is spent on ground that ends up covered
  return { ground, u };
}

/* A lamp: a shadow-casting spot, and the shaft it makes in the haze. */
export function lamp(scene, { at, to, colour = 0xffb46b, power = 60, angle = 0.6, haze = 0.5, shadow = 1024, reach = 9, blur = 6, length }) {
  const light = new SpotLight(colour, power, reach, angle, 0.75, 1.7);
  light.position.set(...at);
  light.target.position.set(...to);
  if (shadow) {
    light.castShadow = true;
    light.shadow.mapSize.setScalar(shadow);
    light.shadow.camera.near = 0.15;
    light.shadow.bias = -0.0006;
    light.shadow.normalBias = 0.018;
    light.shadow.radius = blur;
  }
  scene.add(light, light.target);
  const from = new Vector3(...at), way = new Vector3(...to).sub(from);
  const long = length ?? way.length() * 1.05;
  const geometry = new ConeGeometry(Math.tan(angle * 0.92) * long, long, 48, 12, true).translate(0, -long / 2, 0);
  const material = new ShaderMaterial({
    transparent: true, depthWrite: false, side: DoubleSide, blending: AdditiveBlending,
    uniforms: { uColour: { value: new Color(colour) }, uPower: { value: haze }, uTime: clock, uNoise: noiseMap, uLong: { value: long } },
    vertexShader: `varying vec3 vWorld, vN, vEye; varying float vDown; uniform float uLong;
      void main() { vec4 w = modelMatrix * vec4(position, 1.); vWorld = w.xyz; vDown = -position.y / uLong;
        vec4 e = viewMatrix * w; vEye = -e.xyz; vN = normalMatrix * normal; gl_Position = projectionMatrix * e; }`,
    fragmentShader: `varying vec3 vWorld, vN, vEye; varying float vDown; uniform vec3 uColour; uniform float uPower, uTime; ${NOISE}
      void main() {
        float edge = pow(abs(dot(normalize(vN), normalize(vEye))), 2.6);
        float smoke = .25 + 1.1 * fbm(vWorld * 1.5 + vec3(uTime * .07, -uTime * .045, uTime * .03));
        float fall = pow(max(1. - vDown, 0.), 1.7) * smoothstep(0., .03, vDown);
        gl_FragColor = vec4(uColour * edge * smoke * fall * uPower * .32, 1.);
      }`,
  });
  const shaft = new Mesh(geometry, material);
  shaft.position.copy(from);
  shaft.quaternion.setFromUnitVectors(new Vector3(0, -1, 0), way.normalize());
  shaft.userData.haze = true;
  scene.add(shaft);
  return {
    light, shaft,
    set(k) {
      light.intensity = power * k;
      light.shadow.autoUpdate = k > 0.01; // a lamp that's off needn't draw its shadows
      material.uniforms.uPower.value = haze * k;
      shaft.visible = haze * k > 0.002;
    },
  };
}

/** Dust, or sparks when `rise` is high: specks carried by the same noise as the haze. */
export function specks(scene, { count = 260, centre = [0, 1.4, 0], spread = [4, 1.6, 3], colour = 0xffd9a8, size = 1, strength = 0.5 }) {
  const position = new Float32Array(count * 3);
  for (let i = 0; i < count * 3; i++) position[i] = random() * 2 - 1;
  const geometry = new BufferGeometry().setAttribute("position", new BufferAttribute(position, 3));
  const uniforms = {
    uTime: clock, uNoise: noiseMap, uColour: { value: new Color(colour) }, uStrength: { value: strength }, uSize: { value: size },
    uCentre: { value: new Vector3(...centre) }, uSpread: { value: new Vector3(...spread) }, uTall: { value: 800 },
  };
  const points = new Points(geometry, new ShaderMaterial({
    transparent: true, depthWrite: false, blending: AdditiveBlending, uniforms,
    vertexShader: `uniform float uTime, uSize, uTall; uniform vec3 uCentre, uSpread; varying float vLit; ${NOISE}
      void main() {
        vec3 p = position; float t = uTime * .03;
        p.x += (vnoise(position * 7. + t * 3.) - .5) * .5; p.z += (vnoise(position * 7. + 50. + t * 3.) - .5) * .5;
        p.y = fract((p.y + t * (.4 + .6 * vhash(position))) * .5 + .5) * 2. - 1.;
        vLit = smoothstep(1., .6, abs(p.y)) * (.3 + .7 * vnoise(position * 40. + uTime * .5));
        vec4 e = viewMatrix * vec4(uCentre + p * uSpread, 1.);
        gl_Position = projectionMatrix * e;
        gl_PointSize = max(1., uSize * uTall * .0085 * (.4 + vhash(position + 3.)) / -e.z);
      }`,
    fragmentShader: `uniform vec3 uColour; uniform float uStrength; varying float vLit;
      void main() { float r = length(gl_PointCoord - .5); gl_FragColor = vec4(uColour * vLit * uStrength * smoothstep(.5, .05, r), 1.); }`,
  }));
  points.frustumCulled = false;
  points.userData.haze = true;
  scene.add(points);
  return uniforms;
}

const FILM = {
  uniforms: { tDiffuse: { value: null }, uTime: clock, uNoise: noiseMap, uExposure: { value: 1 }, uGrain: { value: 0.045 } },
  vertexShader: "varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }",
  fragmentShader: `uniform sampler2D tDiffuse; uniform float uTime, uExposure, uGrain; varying vec2 vUv; ${NOISE}
    vec3 filmic(vec3 x) { return clamp((x * (2.51 * x + .03)) / (x * (2.43 * x + .59) + .14), 0., 1.); }
    void main() {
      vec2 off = vUv - .5;
      float r2 = dot(off, off);
      vec3 c = vec3(texture2D(tDiffuse, vUv - off * r2 * .006).r, texture2D(tDiffuse, vUv).g, texture2D(tDiffuse, vUv + off * r2 * .006).b);
      if (!all(lessThan(abs(c), vec3(1e4)))) c = vec3(0.);
      c = filmic(c * uExposure * .78);
      c = pow(c, vec3(1. / 2.2));
      c += (vhash(vec3(gl_FragCoord.xy, mod(uTime * 24., 97.))) - .5) * uGrain * (1. - .6 * c);
      gl_FragColor = vec4(c, 1.);
    }`,
};

/** `build(stage)` fills the scene and returns `pose(t, time, { from, at })`, which moves everything
 *  to scroll position `t`. `shots` is a camera position, target and phone distance for each step. */
/** `view` holds the canvas and its size on the page, kept up to date by perform.js. */
export async function createStage(view, { lighting, ambience = 0.35, sky = 0x0a1013, haze = 0.05, ground, shots, exposure = 1, bloom = 0.35, build }) {
  const renderer = new WebGLRenderer({ canvas: view.canvas, antialias: false, powerPreference: "high-performance" });
  renderer.toneMapping = NoToneMapping;
  // Asking each shader whether it compiled makes the browser wait for it.
  renderer.debug.checkShaderErrors = new URLSearchParams(location.search).has("debug");
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = PCFShadowMap;
  renderer.shadowMap.autoUpdate = false; // once a frame, not once for each view of it

  const scene = new Scene();
  scene.background = new Color(sky);
  scene.fog = new FogExp2(sky, haze);
  scene.environmentIntensity = ambience;
  const camera = new PerspectiveCamera(32, 1, 0.1, 70);

  const [sphere, floor, pose] = await Promise.all([
    new HDRLoader().loadAsync(`${FILES}${lighting}.hdr`),
    ground ? wetGround(ground.scan, ground.size ?? 3, { puddles: ground.puddles ?? 0.48, tint: ground.tint ?? 0xffffff }) : null,
    build({ scene, renderer }),
  ]);
  sphere.mapping = EquirectangularReflectionMapping;
  const pmrem = new PMREMGenerator(renderer);
  scene.environment = pmrem.fromEquirectangular(sphere).texture;
  pmrem.dispose();
  sphere.dispose();
  if (floor) scene.add(floor.ground);
  // The fog reads the shared noise, so every fogged material needs it, scanned objects included.
  scene.traverse((o) => {
    for (const m of [o.material].flat()) {
      if (!m || !m.fog || m.userData.fogged || Object.hasOwn(m, "onBeforeCompile")) continue;
      m.userData.fogged = true;
      m.onBeforeCompile = (shader) => (shader.uniforms.uNoise = noiseMap);
    }
  });

  /* Finish: contact shadows, a little glow around lamps, then exposure and grain. */
  const composer = new EffectComposer(renderer, new WebGLRenderTarget(1, 1, { type: HalfFloatType }));
  const occlusion = new N8AOPass(scene, camera, 1, 1);
  Object.assign(occlusion.configuration, { aoRadius: 0.55, distanceFalloff: 0.7, intensity: 3.2, halfRes: true, gammaCorrection: false });
  occlusion.setQualityMode("Low");
  occlusion.beautyRenderTarget.samples = 2;
  const glow = new UnrealBloomPass(new Vector2(1, 1), bloom, 0.55, 1);
  const fullSize = glow.setSize.bind(glow);
  glow.setSize = (w, h) => fullSize(w / 2, h / 2); // it's a blur, so half size looks the same
  // One invalid pixel would be smeared over the whole picture by the glow, so it stops here.
  const bright = glow.materialHighPassFilter;
  bright.fragmentShader = bright.fragmentShader.replace(/vec4 texel = ([^;]+);/, "vec4 texel = $1; if (!all(lessThan(abs(texel.rgb), vec3(1e4)))) texel = vec4(0.); texel = min(texel, vec4(40.));");
  const film = new ShaderPass(FILM);
  film.uniforms.uExposure.value = exposure;
  composer.addPass(occlusion);
  composer.addPass(glow);
  composer.addPass(film);

  const mirror = new WebGLRenderTarget(1, 1, { type: HalfFloatType });
  const other = new PerspectiveCamera(), look = new Vector3();
  function reflect() {
    // The same view from below the floor, so the picture lines up with the point it reflects.
    other.position.copy(camera.position);
    other.position.y *= -1;
    camera.getWorldDirection(look).add(camera.position);
    look.y *= -1;
    other.up.set(0, 1, 0).applyQuaternion(camera.quaternion);
    other.up.y *= -1;
    other.up.negate();
    other.lookAt(look);
    other.updateMatrixWorld(true);
    other.projectionMatrix.copy(camera.projectionMatrix);
    other.projectionMatrix.elements[9] *= -1;
    other.projectionMatrixInverse.copy(other.projectionMatrix).invert();
    floor.u.uMirrorMatrix.value.set(0.5, 0, 0, 0.5, 0, 0.5, 0, 0.5, 0, 0, 0.5, 0.5, 0, 0, 0, 1)
      .multiply(other.projectionMatrix).multiply(other.matrixWorldInverse);
    floor.ground.visible = false;
    renderer.setRenderTarget(mirror);
    renderer.clear();
    renderer.render(scene, other);
    renderer.setRenderTarget(null);
    floor.ground.visible = true;
    floor.u.uMirror.value = mirror.texture;
  }

  /* Each level is a budget of pixels, in millions, and what to spend on contact shadows and
     reflections. The level is picked by timing a few hidden frames, then only ever goes down. */
  const LEVELS = [
    { pixels: 0.45, ao: false, mirror: 0.3 }, { pixels: 0.65, ao: true, mirror: 0.35 }, { pixels: 0.8, ao: true, mirror: 0.35 },
    { pixels: 1.1, ao: true, mirror: 0.35 }, { pixels: 1.8, ao: true, mirror: 0.4 }, { pixels: 3.6, ao: true, mirror: 0.5 },
  ];
  let level = 3;
  let odd = false, slow = 0, frames = 0, size = [0, 0], phone = false;
  function resize(force) {
    const w = view.width, h = view.height;
    if (!w || !h || (!force && w === size[0] && h === size[1])) return;
    size = [w, h];
    phone = w < 832;
    const q = LEVELS[level], ratio = Math.min(view.ratio, 2, Math.sqrt((q.pixels * 1e6) / (w * h)));
    renderer.setPixelRatio(ratio);
    renderer.setSize(w, h, false);
    composer.setPixelRatio(ratio);
    composer.setSize(w, h);
    // Without contact shadows the pass still draws the scene; it just skips the costly part.
    occlusion.configuration.aoSamples = q.ao ? 8 : 1;
    occlusion.configuration.denoiseSamples = q.ao ? 4 : 1;
    occlusion.configuration.intensity = q.ao ? 3.2 : 0;
    if (floor) {
      floor.u.uMirrorOn.value = q.mirror ? 1 : 0;
      if (q.mirror) mirror.setSize(Math.ceil(w * ratio * q.mirror), Math.ceil(h * ratio * q.mirror));
    }
    camera.aspect = w / h;
    camera.fov = phone ? 46 : 32;
    camera.updateProjectionMatrix();
    scene.traverse((o) => o.isPoints && (o.material.uniforms.uTall.value = h * ratio));
  }

  const rest = () => new Promise((resolve) => setTimeout(resolve));
  // Compiled in the background, into the same kind of target they'll be drawn to, so the page
  // stays smooth while the scene gets ready.
  resize();
  renderer.setRenderTarget(mirror);
  scene.traverse((o) => (o.visible = true));
  await renderer.compileAsync(scene, camera);
  const images = new Set();
  scene.traverse((o) => o.material && Object.values(o.material).forEach((v) => v?.isTexture && v.image && images.add(v)));
  for (const image of images) {
    renderer.initTexture(image);
    await rest();
  }
  renderer.setRenderTarget(null);

  const keys = shots.map(([from, at, back = 1.2]) => [new Vector3(...from), new Vector3(...at), back]);
  const from = new Vector3(), at = new Vector3(), pointer = new Vector2(), eased = new Vector2();
  const stage = {
    renderer, camera, scene, composer, levels: LEVELS,
    get level() { return level; },
    set level(n) { level = n; resize(true); },
    setPointer: (x, y) => pointer.set(x, y),
    /** `dt` of Infinity jumps straight to a still picture. */
    render(t, dt, time) {
      if (dt !== Infinity && dt > 0) {
        frames++;
        if (frames > 10) slow = slow ? lerp(slow, dt, 0.06) : dt;
        if (frames > 50 && slow > 0.025 && level > 0) {
          level--;
          frames = 0;
          slow = 0;
          resize(true);
        }
      }
      resize();
      if (!size[0]) return;
      clock.value = time;
      t = MathUtils.clamp(t, 0, keys.length - 1);
      eased.lerp(pointer, dt === Infinity ? 1 : 1 - Math.exp(-dt * 4));
      const leg = Math.min(Math.floor(t), Math.max(0, keys.length - 2)), next = Math.min(leg + 1, keys.length - 1);
      const k = MathUtils.smoothstep(t - leg, 0.12, 0.88);
      from.lerpVectors(keys[leg][0], keys[next][0], k);
      at.lerpVectors(keys[leg][1], keys[next][1], k);
      if (phone) from.sub(at).multiplyScalar(lerp(keys[leg][2], keys[next][2], k)).add(at);
      pose(t, time, { from, at });
      // Text is on the left of a wide screen, so the picture moves right. On a phone the text is
      // above it for the first screen and below it after that.
      const [w, h] = size;
      if (phone) camera.setViewOffset(w, h, 0, h * lerp(-0.3, 0.2, MathUtils.smoothstep(t, 0.1, 0.8)), w, h);
      else camera.setViewOffset(w, h, -w * 0.2, 0, w, h);
      camera.position.copy(from);
      const far = from.distanceTo(at) * 0.035;
      camera.position.x += eased.x * far;
      camera.position.y = Math.max(0.12, camera.position.y - eased.y * far * 0.6);
      camera.lookAt(at);
      camera.updateMatrixWorld(true);
      renderer.shadowMap.needsUpdate = odd = !odd || dt === Infinity;
      if (floor && LEVELS[level].mirror) reflect();
      composer.render();
    },
  };

  const gl = renderer.getContext(), pixel = new Uint8Array(4);
  const timed = () => {
    const began = performance.now();
    stage.render(Math.min(1, keys.length - 1), Infinity, 30);
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel); // waits for the graphics card
    return performance.now() - began;
  };
  const measure = async (n) => {
    level = n;
    resize(true);
    await rest();
    timed();
    return Math.min(timed(), timed(), timed());
  };
  // Aim for 60 frames a second. Waiting for each frame makes it look slower than it will run.
  await measure(3);
  if ((await measure(3)) < 9) {
    while (level < LEVELS.length - 1 && (await measure(level + 1)) < 14);
    if (level > 3 && Math.min(timed(), timed()) >= 14) level--;
  } else {
    while (level > 1 && Math.min(timed(), timed()) > 21) await measure(level - 1);
  }
  resize(true);
  return stage;
}
