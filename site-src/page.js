// Smooth scrolling, on every page. Left off for anyone who has asked their system for less motion.
import Lenis from "lenis";

export const calm = matchMedia("(prefers-reduced-motion: reduce)");
export const lenis = calm.matches ? null : new Lenis({ autoRaf: true, anchors: true, lerp: 0.09 });
calm.addEventListener("change", () => location.reload());
