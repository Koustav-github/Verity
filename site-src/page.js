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

/* One pill slides between a list's links: to the one being pointed at or tabbed to, then home to
   the current one. It stretches as it goes and settles with a bounce. */
function glide(list) {
  const links = [...list.querySelectorAll("a")], pill = document.createElement(list.matches("ol") ? "li" : "span");
  const home = () => links.find((a) => a.hasAttribute("aria-current"));
  let on = null, held = false;
  pill.className = "pill";
  pill.setAttribute("aria-hidden", "true");
  list.prepend(pill);
  list.classList.add("glides");
  function go(link, jump) {
    links.forEach((a) => a.classList.toggle("lit", a === link));
    pill.classList.toggle("on", !!link);
    if (!link) return void (on = null);
    if (!link.offsetWidth) return; // the menu is folded away
    const slides = on && !jump, moved = on !== link, down = on && on.offsetTop !== link.offsetTop;
    pill.style.transition = slides ? "" : "none";
    pill.style.translate = `${link.offsetLeft}px ${link.offsetTop}px`;
    pill.style.width = `${link.offsetWidth}px`;
    pill.style.height = `${link.offsetHeight}px`;
    if (!slides) pill.offsetWidth; // take up the place before moving again
    pill.style.transition = "";
    if (moved && !calm.matches) {
      const long = down ? "0.94 1.25" : "1.16 0.74", squat = down ? "1.04 0.88" : "0.94 1.12";
      pill.animate(slides ? { scale: ["1", long, squat, "1.02 0.97", "1"], offset: [0, 0.3, 0.6, 0.82, 1] } : { scale: ["0.6", "1.1", "0.97", "1"] }, { duration: 520, easing: "ease-out" });
      if (held) link.animate({ translate: ["0", "0 -3px", "0 1px", "0"] }, { duration: 420, easing: "ease-out" });
    }
    on = link;
  }
  const hold = (link) => { held = true; go(link); }, release = () => { held = false; go(home()); };
  list.addEventListener("pointerover", (e) => e.pointerType === "mouse" && e.target.closest("a") && hold(e.target.closest("a")));
  list.addEventListener("pointerleave", release);
  list.addEventListener("focusin", (e) => e.target.matches("a:focus-visible") && hold(e.target));
  list.addEventListener("focusout", release);
  new ResizeObserver(() => go(held ? on : home(), true)).observe(list);
  new MutationObserver(() => held || go(home())).observe(list, { subtree: true, attributeFilter: ["aria-current"] });
  go(home());
}
document.querySelectorAll(".top nav, .contents ol").forEach(glide);

// The pictures beside the steps play once, when they come into view.
const seen = new IntersectionObserver((entries) => entries.forEach((e) => {
  if (!e.isIntersecting) return;
  e.target.classList.remove("waits");
  seen.unobserve(e.target);
}), { threshold: 0.6 });
document.querySelectorAll(".lead").forEach((lead) => {
  lead.classList.add("waits");
  seen.observe(lead);
});
