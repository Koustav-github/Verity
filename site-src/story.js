// Ties the page to its scene. The scene runs in a worker, so loading it never holds up scrolling or
// clicks. Until it's ready, or where it can't run, the still picture of its first frame stays up.
import { calm } from "./page.js";

const story = document.querySelector(".story");
const view = story.querySelector(".view"), canvas = view.querySelector("canvas"), still = view.querySelector("img");
const panels = [...story.querySelectorAll(".panel")];
const query = new URLSearchParams(location.search);
let worker = null, goal = 0, steps = [];

function where() {
  const centres = panels.map((p) => {
    const r = p.getBoundingClientRect();
    return r.top + r.height / 2 - innerHeight / 2;
  });
  if (centres[0] >= 0) return 0;
  for (let i = 1; i < centres.length; i++) if (centres[i] >= 0) return i - centres[i] / (centres[i] - centres[i - 1]);
  return centres.length - 1;
}
let queued = false;
function follow() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => {
    queued = false;
    goal = where();
    panels.forEach((p, i) => p.style.setProperty("--near", Math.max(0, Math.min(1, 1.9 - Math.abs(goal - i) * 2.6))));
    steps.forEach((s, i) => (s.style.opacity = i + 1 === Math.round(goal) ? 1 : 0));
    worker?.postMessage({ goal });
  });
}
addEventListener("scroll", follow, { passive: true });
addEventListener("resize", follow);
follow();

const size = () => ({ width: view.clientWidth, height: view.clientHeight, ratio: devicePixelRatio });

function start() {
  worker = new Worker(`/js/${story.dataset.scene}.js${location.search}`, { type: "module" });
  worker.onmessage = ({ data }) => {
    if (data.ready) {
      canvas.classList.add("ready");
      setTimeout(() => steps.splice(0).forEach((s) => s.remove()), 1000);
    }
    if (data.failed) console.warn("The 3D scene is off:", data.failed);
    if (data.stats) window.stage = data.stats;
  };
  worker.onerror = (e) => console.warn("The 3D scene is off:", e.message);
  const offscreen = canvas.transferControlToOffscreen();
  worker.postMessage({ canvas: offscreen, calm: calm.matches, goal, ...size() }, [offscreen]);
  new ResizeObserver(() => worker.postMessage(size())).observe(view);
  new IntersectionObserver(([entry]) => worker.postMessage({ visible: entry.isIntersecting })).observe(view);
  if (matchMedia("(pointer: fine)").matches && !calm.matches) {
    addEventListener("pointermove", (e) => worker.postMessage({ pointer: [e.clientX / innerWidth - 0.5, e.clientY / innerHeight - 0.5] }), { passive: true });
  }
}

// A still for every step, so the picture follows the reader before the scene is there, or instead of it.
steps = panels.slice(1).map((_, i) => {
  const step = new Image();
  step.alt = "";
  step.style.opacity = 0;
  step.src = still.currentSrc.replace(".webp", `-${i + 1}.webp`);
  canvas.before(step);
  return step;
});

if (window.WebGL2RenderingContext && canvas.transferControlToOffscreen && !query.has("off")) {
  start();
}
