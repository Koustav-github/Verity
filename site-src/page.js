// Smooth scrolling, on every page. Left off for anyone who has asked their system for less motion.
import Lenis from "lenis";

export const calm = matchMedia("(prefers-reduced-motion: reduce)");
export const lenis = calm.matches ? null : new Lenis({ autoRaf: true, anchors: true, lerp: 0.09 });
calm.addEventListener("change", () => location.reload());

/* The header stays put. It turns solid once something is underneath it, and on a phone its links
   fold away behind a button. */
const head = document.querySelector(".top"), menu = head.querySelector(".menu");
const settle = () => head.classList.toggle("solid", scrollY > 24);
addEventListener("scroll", settle, { passive: true });
settle();
function fold(open) {
  head.classList.toggle("open", open);
  menu.setAttribute("aria-expanded", open);
}
menu.addEventListener("click", () => fold(!head.classList.contains("open")));
head.querySelector("nav").addEventListener("click", (e) => e.target.closest("a") && fold(false));
addEventListener("keydown", (e) => e.key === "Escape" && fold(false));
