import { calm, lenis } from "./page.js";
import { createYard } from "./scene.js";

const story = document.querySelector(".story");
const canvas = document.getElementById("yard");
const panels = [...story.querySelectorAll(".panel")];

async function start() {
  // The lettering on the container is drawn once, so its typeface has to be there first.
  await Promise.race([
    Promise.all([
      document.fonts.load("700 40px 'IBM Plex Sans Condensed'"),
      document.fonts.load("600 40px 'IBM Plex Sans'"),
    ]),
    new Promise((resolve) => setTimeout(resolve, 2500)),
  ]);
  const yard = createYard(canvas);
  // Only now does the page switch to its tall layout. Without WebGL it stays a normal page.
  document.documentElement.classList.add("has-yard");
  lenis?.resize();

  let shown = null, last = performance.now(), visible = true;
  new IntersectionObserver(([entry]) => (visible = entry.isIntersecting)).observe(canvas);
  if (matchMedia("(pointer: fine)").matches && !calm.matches) {
    addEventListener("pointermove", (e) => yard.setPointer(e.clientX / innerWidth - 0.5, e.clientY / innerHeight - 0.5), { passive: true });
  }

  // How far through the story the reader is, in panels.
  function where() {
    const middle = innerHeight / 2;
    const centres = panels.map((p) => {
      const r = p.getBoundingClientRect();
      return r.top + r.height / 2 - middle;
    });
    if (centres[0] >= 0) return 0;
    for (let i = 1; i < centres.length; i++) {
      if (centres[i] >= 0) return i - centres[i] / (centres[i] - centres[i - 1]);
    }
    return centres.length - 1;
  }

  function frame(now) {
    requestAnimationFrame(frame);
    const dt = Math.min((now - last) / 1000, 0.1);
    last = now;
    if (!visible) return;
    const goal = where();
    panels.forEach((p, i) => p.style.setProperty("--near", Math.max(0, Math.min(1, 1.9 - Math.abs(goal - i) * 2.6))));
    const night = goal > 4.5;
    story.classList.toggle("night", night);
    if (calm.matches) {
      // No travelling: each step is a still picture.
      const still = Math.round(goal);
      if (still !== shown || canvas.width === 0) yard.render(still, night ? 1 : 0, Infinity, 0);
      shown = still;
      return;
    }
    shown = shown === null ? goal : shown + (goal - shown) * (1 - Math.exp(-dt * 9));
    yard.render(shown, night ? 1 : 0, dt, now / 1000);
  }
  requestAnimationFrame(frame);
  if (calm.matches) addEventListener("resize", () => (shown = null));
}

start().catch((error) => console.warn("The 3D scene is off:", error.message));
