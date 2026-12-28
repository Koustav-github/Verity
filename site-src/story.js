// Ties a scene to the page: how far the reader has scrolled through the panels decides what the
// scene shows. Without WebGL nothing here runs and the page stays a plain, readable one.
import { calm, lenis } from "./page.js";

export async function tell(createScene) {
  const story = document.querySelector(".story");
  const canvas = story.querySelector("canvas");
  const panels = [...story.querySelectorAll(".panel")];
  try {
    if (!window.WebGL2RenderingContext) return;
    // The tall layout goes on first, so the page doesn't jump when the scene has loaded.
    document.documentElement.classList.add("has-scene");
    lenis?.resize();
    if (location.hash.length > 1) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    await Promise.race([
      Promise.all([document.fonts.load("700 40px 'IBM Plex Sans Condensed'"), document.fonts.load("500 40px 'IBM Plex Mono'")]),
      new Promise((resolve) => setTimeout(resolve, 2500)),
    ]);
    run(await createScene(canvas));
  } catch (error) {
    document.documentElement.classList.remove("has-scene");
    lenis?.resize();
    console.warn("The 3D scene is off:", error.message);
  }

  function run(stage) {
    let shown = null, last = performance.now(), visible = true;
    new IntersectionObserver(([entry]) => (visible = entry.isIntersecting)).observe(canvas);
    if (matchMedia("(pointer: fine)").matches && !calm.matches) {
      addEventListener("pointermove", (e) => stage.setPointer(e.clientX / innerWidth - 0.5, e.clientY / innerHeight - 0.5), { passive: true });
    }
    function where() {
      const centres = panels.map((p) => {
        const r = p.getBoundingClientRect();
        return r.top + r.height / 2 - innerHeight / 2;
      });
      if (centres[0] >= 0) return 0;
      for (let i = 1; i < centres.length; i++) if (centres[i] >= 0) return i - centres[i] / (centres[i] - centres[i - 1]);
      return centres.length - 1;
    }
    function frame(now) {
      requestAnimationFrame(frame);
      const dt = (now - last) / 1000;
      last = now;
      if (!visible || document.hidden) return;
      const goal = where();
      panels.forEach((p, i) => p.style.setProperty("--near", Math.max(0, Math.min(1, 1.9 - Math.abs(goal - i) * 2.6))));
      if (calm.matches) {
        // No travelling: each step is a still picture.
        const still = Math.round(goal);
        if (still !== shown) stage.render(still, Infinity, 3);
        shown = still;
        return;
      }
      const step = Math.min(dt, 0.1);
      shown = shown === null ? goal : shown + (goal - shown) * (1 - Math.exp(-step * 7));
      stage.render(shown, step, now / 1000);
    }
    if (calm.matches) addEventListener("resize", () => (shown = null));
    requestAnimationFrame(frame);
    requestAnimationFrame(() => requestAnimationFrame(() => canvas.classList.add("ready")));
    if (new URLSearchParams(location.search).has("debug")) window.stage = stage;
  }
}
