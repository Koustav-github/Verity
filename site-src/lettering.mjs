// Draws the home page headline: node lettering.mjs
// The letters are our own. Each is one even stroke with squared curves, cut in places
// the way a stencil is, but only where the cut can't turn one letter into another. Units: baseline 100, x-height 40, capitals 2, all measured on the
// middle of a stroke 15 wide.
import fs from "fs";

const LINES = ["Your model is", "trained. Let’s", "get it live."];
const STROKE = 15, GAP = 19, SPACE = 30, PITCH = 142;
const stem = (x, from = 32.5, to = 107.5) => `M${x} ${from}V${to}`;
const bowl = "M42 40H22A22 22 0 0 0 0 62V78A22 22 0 0 0 22 100H54";

// [width between the outer strokes, strokes, needs trimming to the letter's height]
const LETTERS = {
  Y: [58, ["M-5 -7.7L29 58L63 -7.7", stem(29, 60)], [-20, -5.5, 100, 113]],
  L: [42, ["M0 -5.5V100H49.5"]],
  a: [54, [bowl, stem(54)]],
  d: [54, [bowl, stem(54, -5.5)]],
  e: [54, ["M12 70H54V62A22 22 0 0 0 32 40H22A22 22 0 0 0 0 62V78A22 22 0 0 0 22 100H50"]],
  g: [54, [bowl, "M54 32.5V114A18 18 0 0 1 36 132H8"]],
  i: [0, [stem(0), "M0 3V18"]],
  l: [14, ["M0 -5.5V84A16 16 0 0 0 16 100H22"]],
  m: [92, [stem(0), "M0 40H28A18 18 0 0 1 46 58V107.5", "M46 58A18 18 0 0 1 64 40H74A18 18 0 0 1 92 58V107.5"]],
  n: [54, [stem(0), "M0 40H32A22 22 0 0 1 54 62V107.5"]],
  o: [54, ["M22 40H32A22 22 0 0 1 54 62V78A22 22 0 0 1 32 100H22A22 22 0 0 1 0 78V62A22 22 0 0 1 22 40Z"]],
  r: [28, [stem(0), "M0 40H34"]],
  s: [48, ["M50 40H15A15 15 0 0 0 15 70H33A15 15 0 0 1 33 100H-2"]],
  t: [28, ["M0 10V82A18 18 0 0 0 18 100H32", "M-16 40H32"]],
  u: [54, ["M0 32.5V78A22 22 0 0 0 22 100H54", stem(54)]],
  v: [54, ["M-3.6 22.5L30.6 117.5", "M57.6 22.5L23.4 117.5"], [-20, 32.5, 100, 75]],
  ".": [0, ["M0 92.5V107.5"]],
  "’": [0, ["M0 -5.5V18"]],
};
// Pairs that would otherwise leave a hole or touch.
const KERN = { Yo: -14, "t’": -8, "’s": -4, "r ": -8, ra: -6, it: 10, "t.": -4, et: 10, " t": 8, ve: -6, iv: -4 };

const clips = {}, groups = [];
let widest = 0, order = 0;
const total = LINES.join("").replace(/ /g, "").length;
LINES.forEach((line, row) => {
  let x = STROKE / 2 + (line[0] === "t" ? 9 : 0);
  [...line].forEach((letter, i) => {
    const kern = KERN[letter + line[i + 1]] ?? 0;
    if (letter === " ") return void (x += SPACE + kern);
    const [width, strokes, clip] = LETTERS[letter];
    if (clip) clips[letter] = clip;
    const lamp = letter === "i" && line.slice(i - 1, i + 2) === "liv";
    const paths = strokes.map((d, s) => `<path${lamp && s ? ' class="lamp"' : ""} pathLength="1" d="${d}"/>`).join("");
    const delay = Math.round((order++ / total) * 650);
    groups.push(`<g transform="translate(${+x.toFixed(1)} ${row * PITCH})"${clip ? ` clip-path="url(#cut-${letter})"` : ""} style="--d:${delay}ms">${paths}</g>`);
    x += width + STROKE + GAP + kern;
    widest = Math.max(widest, x - GAP - STROKE / 2 );
  });
});
const defs = Object.entries(clips).map(([l, [x, y, w, h]]) => `<clipPath id="cut-${l}"><path d="M${x} ${y}h${w}v${h}h${-w}z"/></clipPath>`).join("");
const height = (LINES.length - 1) * PITCH + 140 + 6;
const svg = `<svg class="lettering" viewBox="0 -6 ${Math.ceil(widest)} ${height + 6}" aria-hidden="true"><defs>${defs}</defs>${groups.join("")}</svg>`;

const page = new URL("../site/index.html", import.meta.url);
const html = fs.readFileSync(page, "utf8");
const h1 = `<h1><span class="visually-hidden">${LINES.join(" ")}</span>${svg}</h1>`;
if (!/<h1>.*<\/h1>/.test(html)) throw new Error("No headline found in index.html");
fs.writeFileSync(page, html.replace(/<h1>.*<\/h1>/, () => h1));
console.log(`headline ${Math.ceil(widest)} x ${height}, ${(h1.length / 1024).toFixed(1)} KB`);
